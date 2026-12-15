"""
FASE 1 DELLA PIPELINE RAG: INDICIZZAZIONE
=========================================
Questo script prende i documenti dalla cartella data/documenti_test/, li spezza
in pezzi, li trasforma in vettori e li salva in Qdrant.

Va eseguito UNA VOLTA per ogni documento nuovo o modificato.
Non usa l'LLM: qui si prepara solo il "magazzino" da cui pescare dopo.

Uso:  python ingestion/ingest.py
"""

import sys
import uuid
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance, FieldCondition, Filter, FilterSelector, MatchValue,
    PayloadSchemaType, PointStruct, VectorParams,
)

# ----------------------------------------------------------------------------
# CONFIGURAZIONE
# ----------------------------------------------------------------------------

# Modello, indirizzi, nome della collection e prefissi arrivano tutti da
# search.py: sono LA STESSA configurazione usata in ricerca e devono restare
# identici. Se si indicizzasse con un modello e si cercasse con un altro, i
# vettori vivrebbero in spazi diversi e i risultati sarebbero casuali.
#
# Per cambiare modello si usa una variabile d'ambiente, senza toccare il codice:
#     $env:MODELLO_EMBEDDING = "BAAI/bge-m3"
sys.path.insert(0, str(Path(__file__).parent))
from search import (  # noqa: E402
    NOME_COLLECTION,
    PREFISSO_DOCUMENTO,
    QDRANT_URL,
    con_intestazione,
)
from search import NOME_MODELLO_EMBEDDING as NOME_MODELLO  # noqa: E402
from modelli import CARTELLA_DOCUMENTI, percorso_modello  # noqa: E402
from lettori import FORMATI_OBSOLETI, FORMATI_SUPPORTATI, leggi_documento  # noqa: E402

# Dopo search/modelli: la modalita' offline e' gia' impostata.
from sentence_transformers import SentenceTransformer  # noqa: E402

# Cartelle da non visitare: roba di sistema o di sviluppo, mai documenti.
CARTELLE_IGNORATE = {".git", ".svn", "__pycache__", "node_modules", ".venv",
                     "$recycle.bin", "system volume information"}

# Dimensione dei pezzi (chunk) in caratteri. ~1200 caratteri sono circa 300 token.
# Troppo piccolo -> perdi il contesto. Troppo grande -> il vettore diventa "sfocato"
# perche' mescola troppi argomenti diversi e la ricerca perde precisione.
DIMENSIONE_CHUNK = 1200

# Quanto testo ripetere tra un chunk e il successivo: serve a non tagliare a meta'
# un concetto che sta a cavallo tra due pezzi.
SOVRAPPOSIZIONE = 200


# ----------------------------------------------------------------------------
# STEP 1 - LETTURA DEI DOCUMENTI
# ----------------------------------------------------------------------------
# Un lettore per formato, in lettori.py: txt, md, pdf, docx, pptx, xlsx, csv.
# Tutti restituiscono testo con i blocchi logici separati da riga vuota.


# ----------------------------------------------------------------------------
# STEP 2 - CHUNKING (spezzare il testo in pezzi)
# ----------------------------------------------------------------------------

def _blocchi_non_troppo_lunghi(testo: str) -> list[str]:
    """
    Spezza il testo sui confini logici (riga vuota) e, se un blocco resta piu'
    lungo di DIMENSIONE_CHUNK, lo spezza ancora: prima per righe, poi, come
    ultima risorsa, per caratteri.

    Serve perche' un blocco non viene mai diviso dal chunker. Senza questo
    passaggio un PDF (che PyMuPDF restituisce con a-capo singoli) diventava un
    unico blocco enorme: il CV di prova era un chunk da 1108 token, e il modello
    di embedding ne legge al massimo 512. Il resto veniva ignorato in silenzio.
    """
    risultato = []
    for blocco in (b.strip() for b in testo.split("\n\n")):
        if not blocco:
            continue
        if len(blocco) <= DIMENSIONE_CHUNK:
            risultato.append(blocco)
            continue

        # Blocco troppo lungo: riaccorpo le sue righe in pezzi della misura giusta.
        corrente = ""
        for riga in (r.strip() for r in blocco.split("\n")):
            if not riga:
                continue
            # Riga singola piu' lunga del limite: taglio per caratteri.
            while len(riga) > DIMENSIONE_CHUNK:
                if corrente:
                    risultato.append(corrente)
                    corrente = ""
                risultato.append(riga[:DIMENSIONE_CHUNK])
                riga = riga[DIMENSIONE_CHUNK:]
            if corrente and len(corrente) + 1 + len(riga) > DIMENSIONE_CHUNK:
                risultato.append(corrente)
                corrente = riga
            else:
                corrente = f"{corrente}\n{riga}" if corrente else riga
        if corrente:
            risultato.append(corrente)
    return risultato


def spezza_in_chunk(testo: str) -> list[str]:
    """
    Raggruppa i blocchi in chunk da ~DIMENSIONE_CHUNK caratteri, senza mai
    tagliare un blocco a meta'.

    SOVRAPPOSIZIONE: il chunk successivo riparte dagli ultimi blocchi INTERI del
    precedente che stanno in SOVRAPPOSIZIONE caratteri. Prima si prendevano gli
    ultimi 200 caratteri grezzi, che tagliavano a meta' riga: nel listino
    lasciavano un "EUR/ora" orfano del proprio prezzo, e su una tabella Excel
    avrebbero separato un importo dal nome del cliente. Blocchi interi o niente.
    """
    blocchi = _blocchi_non_troppo_lunghi(testo)

    chunk: list[str] = []
    corrente: list[str] = []
    lunghezza = 0

    for blocco in blocchi:
        if corrente and lunghezza + len(blocco) > DIMENSIONE_CHUNK:
            chunk.append("\n\n".join(corrente))

            # Coda da ripetere: blocchi interi, a partire dall'ultimo.
            coda, lunghezza_coda = [], 0
            for precedente in reversed(corrente):
                if lunghezza_coda + len(precedente) > SOVRAPPOSIZIONE:
                    break
                coda.insert(0, precedente)
                lunghezza_coda += len(precedente)
            # Se la coda coincide con tutto il chunk, ripeterla duplicherebbe
            # solo contenuto: meglio nessuna sovrapposizione.
            if len(coda) == len(corrente):
                coda, lunghezza_coda = [], 0
            corrente, lunghezza = coda, lunghezza_coda

        corrente.append(blocco)
        lunghezza += len(blocco)

    if corrente:
        chunk.append("\n\n".join(corrente))
    return chunk


# ----------------------------------------------------------------------------
# STEP 3 - PREPARAZIONE DELLA COLLECTION SU QDRANT
# ----------------------------------------------------------------------------

def crea_indici_payload(client: QdrantClient) -> None:
    """
    Indici sui campi del payload usati nei filtri (non nella ricerca vettoriale):
      - "fonte"        per cancellare tutti i chunk di un file quando lo si
                       reindicizza, e per leggere i chunk di un documento
      - "indice_chunk" per leggere i vicini di un chunk (espandi_contesto)
    Senza indice Qdrant funziona lo stesso, ma scorre tutti i punti.
    """
    client.create_payload_index(NOME_COLLECTION, "fonte", PayloadSchemaType.KEYWORD)
    client.create_payload_index(NOME_COLLECTION, "indice_chunk", PayloadSchemaType.INTEGER)
    # "cartelle" e' una lista: Qdrant considera il filtro soddisfatto se UNO
    # qualsiasi dei suoi elementi combacia. Cosi' si potra' cercare solo dentro
    # "Bianchi Costruzioni" o solo dentro "2026".
    client.create_payload_index(NOME_COLLECTION, "cartelle", PayloadSchemaType.KEYWORD)


def prepara_collection(client: QdrantClient, dimensione_vettore: int) -> None:
    """
    Crea la collection se non esiste.

    dimensione_vettore deve corrispondere ESATTAMENTE all'output del modello di
    embedding (384 per e5-small, 1024 per bge-m3). Se cambi modello devi
    ricreare la collection da zero, altrimenti Qdrant rifiuta i vettori.

    Distance.COSINE = misura di similarita' basata sull'angolo tra i vettori,
    ignorando la loro lunghezza. E' lo standard per la ricerca semantica.
    """
    if client.collection_exists(NOME_COLLECTION):
        # Controllo che la dimensione combaci: se hai cambiato modello di
        # embedding, i nuovi vettori non entrerebbero e Qdrant rifiuterebbe
        # l'inserimento con un errore poco leggibile. Meglio dirlo prima.
        esistente = client.get_collection(NOME_COLLECTION)
        dim_esistente = esistente.config.params.vectors.size

        if dim_esistente != dimensione_vettore:
            print(f"[!] INCOMPATIBILITA' DI DIMENSIONE")
            print(f"    La collection '{NOME_COLLECTION}' contiene vettori da "
                  f"{dim_esistente} dimensioni,")
            print(f"    ma il modello attuale ne produce {dimensione_vettore}.")
            print()
            print("    Hai cambiato modello di embedding. La dimensione e' fissata")
            print("    alla creazione della collection e non si puo' modificare.")
            print()
            print("    Cancella la collection e reindicizza tutto:")
            print(f"      curl -X DELETE http://localhost:6333/collections/{NOME_COLLECTION}")
            print("      python ingestion\\ingest.py")
            raise SystemExit(1)

        # Idempotente: se gli indici esistono gia' Qdrant non fa nulla. Serve per
        # le collection create prima che venissero introdotti.
        crea_indici_payload(client)
        print(f"[i] Collection '{NOME_COLLECTION}' gia' esistente, la riuso.")
        return

    client.create_collection(
        collection_name=NOME_COLLECTION,
        vectors_config=VectorParams(size=dimensione_vettore, distance=Distance.COSINE),
    )
    crea_indici_payload(client)
    print(f"[+] Creata collection '{NOME_COLLECTION}' (vettori da {dimensione_vettore} dim).")


# ----------------------------------------------------------------------------
# MAIN - orchestrazione dell'intera pipeline
# ----------------------------------------------------------------------------

def fonte_di(percorso: Path) -> str:
    """
    L'identificatore di un documento: il percorso RELATIVO alla cartella dei
    documenti, sempre con "/" anche su Windows.

        C:\\...\\documenti\\Clienti\\Bianchi Costruzioni\\2026\\contratto.pdf
        ->  "Clienti/Bianchi Costruzioni/2026/contratto.pdf"

    Relativo e non assoluto perche' l'archivio puo' cambiare posizione (o essere
    una cartella di rete montata diversamente) senza invalidare l'indice.
    Il nome file da solo non basterebbe: in un archivio vero i "contratto.pdf"
    sono decine, in cartelle diverse, e sarebbero lo stesso documento per noi.
    """
    return percorso.relative_to(CARTELLA_DOCUMENTI).as_posix()


def rimuovi_documenti_spariti(client: QdrantClient, fonti_presenti: set[str]) -> None:
    """
    Cancella i chunk dei documenti che non esistono piu' sul disco.

    Senza questo, un file cancellato o spostato continuerebbe a comparire nelle
    risposte: il sistema citerebbe un documento che l'utente non trova piu'.
    (Scorre tutti i punti chiedendo solo il campo "fonte". Su archivi molto
    grandi diventera' un passaggio da fare in modo piu' furbo.)
    """
    fonti_indicizzate, offset = set(), None
    while True:
        punti, offset = client.scroll(
            collection_name=NOME_COLLECTION, limit=1000, offset=offset,
            with_payload=["fonte"], with_vectors=False,
        )
        fonti_indicizzate.update(p.payload["fonte"] for p in punti)
        if offset is None:
            break

    spariti = fonti_indicizzate - fonti_presenti
    for fonte in sorted(spariti):
        client.delete(
            collection_name=NOME_COLLECTION,
            points_selector=FilterSelector(filter=Filter(must=[
                FieldCondition(key="fonte", match=MatchValue(value=fonte))
            ])),
        )
        print(f"[-] {fonte}: non esiste piu' sul disco, chunk rimossi")

def main() -> None:
    # --- Carico il modello di embedding dalla cartella locale.
    # Nessun download e nessuna rete: se il modello manca, percorso_modello si
    # ferma e indica di eseguire scarica_modelli.py.
    print(f"[.] Carico il modello '{NOME_MODELLO}' dalla cartella locale...")
    modello = SentenceTransformer(percorso_modello(NOME_MODELLO))
    dimensione_vettore = modello.get_sentence_embedding_dimension()
    print(f"[+] Modello pronto. Produce vettori da {dimensione_vettore} dimensioni.")

    # --- Mi collego a Qdrant (il container Docker).
    # timeout=60: il default (5 s) basta per le singole ricerche, ma durante
    # un'indicizzazione lunga una pausa della macchina o del container fa
    # fallire tutto il lavoro. Meglio aspettare che ricominciare da capo.
    client = QdrantClient(url=QDRANT_URL, timeout=60)
    prepara_collection(client, dimensione_vettore)

    # --- Leggo tutti i file supportati, SOTTOCARTELLE COMPRESE.
    # rglob("*") scende ricorsivamente: in azienda i documenti stanno in alberi
    # tipo Clienti/Bianchi Costruzioni/2026/Contratti/, e quell'albero e'
    # informazione preziosa (vedi percorso_leggibile in search.py).
    print(f"[.] Scansione di {CARTELLA_DOCUMENTI} (sottocartelle comprese)...")
    tutti = sorted(
        f for f in CARTELLA_DOCUMENTI.rglob("*")
        if f.is_file()
        # nessun pezzo del percorso deve essere una cartella da ignorare o nascosta
        and not any(p.lower() in CARTELLE_IGNORATE or p.startswith(".")
                    for p in f.relative_to(CARTELLA_DOCUMENTI).parts[:-1])
    )
    file_da_processare = [f for f in tutti if f.suffix.lower() in FORMATI_SUPPORTATI]

    # Meglio dire cosa si scarta che ignorarlo in silenzio.
    # "~$..." sono i file temporanei che Office crea mentre un documento e' aperto.
    for f in tutti:
        estensione = f.suffix.lower()
        if estensione in FORMATI_OBSOLETI:
            print(f"[!] {fonte_di(f)}: non letto - {FORMATI_OBSOLETI[estensione]}")
        elif estensione not in FORMATI_SUPPORTATI and not f.name.startswith("~$"):
            print(f"[i] {fonte_di(f)}: formato {estensione or '(nessuno)'} non gestito, ignorato")
    file_da_processare = [f for f in file_da_processare if not f.name.startswith("~$")]

    if not file_da_processare:
        print(f"[!] Nessun documento trovato in {CARTELLA_DOCUMENTI}")
        return

    punti_totali = 0

    limite_token = modello.max_seq_length

    for percorso in file_da_processare:
        fonte = fonte_di(percorso)

        # Un file rotto non deve fermare l'indicizzazione di tutti gli altri.
        try:
            testo = leggi_documento(percorso)
        except Exception as errore:
            print(f"[!] {fonte}: impossibile leggerlo ({type(errore).__name__}: {errore})")
            continue

        if not testo.strip():
            print(f"[!] {fonte}: nessun testo estratto (PDF scansionato? servira' OCR)")
            continue

        pezzi = spezza_in_chunk(testo)

        # --- Trasformo i pezzi in vettori (questa e' l'operazione pesante).
        # Passo tutta la lista in una volta: sentence-transformers li elabora
        # in batch, molto piu' veloce che uno alla volta.
        # Il modello legge il chunk CON IL PERCORSO del documento in testa (vedi
        # con_intestazione in search.py); nel payload resta il testo pulito.
        testi_con_prefisso = [PREFISSO_DOCUMENTO + con_intestazione(fonte, p) for p in pezzi]
        vettori = modello.encode(testi_con_prefisso, show_progress_bar=False)

        # --- Costruisco i "punti" da inserire in Qdrant.
        # Ogni punto = un id + il vettore + il payload (i metadati).
        # Il payload e' fondamentale: contiene il testo originale (che serve poi
        # per costruire il prompt dell'LLM) e la fonte (che serve per citarla
        # nella risposta, cosi' l'utente puo' verificare).
        punti = []
        for indice, (pezzo, vettore) in enumerate(zip(pezzi, vettori)):
            # ID deterministico: se rilanci lo script sullo stesso file, i punti
            # vengono SOVRASCRITTI invece che duplicati.
            id_punto = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{fonte}:{indice}"))

            punti.append(PointStruct(
                id=id_punto,
                vector=vettore.tolist(),
                payload={
                    "testo": pezzo,
                    "fonte": fonte,
                    # Le cartelle come lista, per poter filtrare la ricerca
                    # ("solo dentro Bianchi Costruzioni", "solo il 2026").
                    "cartelle": list(percorso.relative_to(CARTELLA_DOCUMENTI).parts[:-1]),
                    "indice_chunk": indice,
                    # Quanti chunk ha il documento: serve a espandi_contesto per
                    # decidere se passare all'LLM il documento intero.
                    "totale_chunk": len(pezzi),
                },
            ))

        # Prima cancello TUTTI i chunk esistenti di questo file, poi inserisco i
        # nuovi. Gli ID deterministici bastavano a sovrascrivere, ma se il file
        # si accorciava (o cambiava il chunker) i chunk in eccesso restavano
        # orfani e continuavano a comparire nelle risposte.
        client.delete(
            collection_name=NOME_COLLECTION,
            points_selector=FilterSelector(filter=Filter(must=[
                FieldCondition(key="fonte", match=MatchValue(value=fonte))
            ])),
        )
        client.upsert(collection_name=NOME_COLLECTION, points=punti)
        punti_totali += len(punti)

        # Rete di sicurezza: un chunk oltre il limite del modello viene troncato
        # in silenzio. Tabelle molto dense di numeri possono superarlo anche
        # sotto i 1200 caratteri.
        troppo_lunghi = sum(
            1 for testo_chunk in testi_con_prefisso
            if len(modello.tokenizer.tokenize(testo_chunk)) > limite_token
        )
        avviso = f"   [!] {troppo_lunghi} oltre {limite_token} token, troncati" if troppo_lunghi else ""
        print(f"[+] {fonte}: {len(pezzi)} chunk indicizzati{avviso}")

    # I documenti cancellati dal disco vanno tolti anche dall'indice.
    rimuovi_documenti_spariti(client, {fonte_di(f) for f in file_da_processare})

    print(f"\n[OK] Indicizzazione completata: {punti_totali} chunk totali in Qdrant.")
    print(f"     Controlla su http://localhost:6333/dashboard#/collections/{NOME_COLLECTION}")


if __name__ == "__main__":
    main()
