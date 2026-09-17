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
)
from search import NOME_MODELLO_EMBEDDING as NOME_MODELLO  # noqa: E402
from modelli import percorso_modello  # noqa: E402
from lettori import FORMATI_OBSOLETI, FORMATI_SUPPORTATI, leggi_documento  # noqa: E402

# Dopo search/modelli: la modalita' offline e' gia' impostata.
from sentence_transformers import SentenceTransformer  # noqa: E402

# Cartella da cui leggere i documenti.
CARTELLA_DOCUMENTI = Path(__file__).parent.parent / "data" / "documenti_test"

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

        # Idempotente: se l'indice esiste gia' Qdrant non fa nulla. Serve per le
        # collection create prima che questo indice venisse introdotto.
        client.create_payload_index(NOME_COLLECTION, "fonte", PayloadSchemaType.KEYWORD)
        print(f"[i] Collection '{NOME_COLLECTION}' gia' esistente, la riuso.")
        return

    client.create_collection(
        collection_name=NOME_COLLECTION,
        vectors_config=VectorParams(size=dimensione_vettore, distance=Distance.COSINE),
    )
    # Indice sul campo "fonte": serve a cancellare velocemente tutti i chunk
    # di un file quando lo si reindicizza.
    client.create_payload_index(NOME_COLLECTION, "fonte", PayloadSchemaType.KEYWORD)
    print(f"[+] Creata collection '{NOME_COLLECTION}' (vettori da {dimensione_vettore} dim).")


# ----------------------------------------------------------------------------
# MAIN - orchestrazione dell'intera pipeline
# ----------------------------------------------------------------------------

def main() -> None:
    # --- Carico il modello di embedding dalla cartella locale.
    # Nessun download e nessuna rete: se il modello manca, percorso_modello si
    # ferma e indica di eseguire scarica_modelli.py.
    print(f"[.] Carico il modello '{NOME_MODELLO}' dalla cartella locale...")
    modello = SentenceTransformer(percorso_modello(NOME_MODELLO))
    dimensione_vettore = modello.get_sentence_embedding_dimension()
    print(f"[+] Modello pronto. Produce vettori da {dimensione_vettore} dimensioni.")

    # --- Mi collego a Qdrant (il container Docker).
    client = QdrantClient(url=QDRANT_URL)
    prepara_collection(client, dimensione_vettore)

    # --- Leggo tutti i file supportati nella cartella.
    tutti = [f for f in sorted(CARTELLA_DOCUMENTI.iterdir()) if f.is_file()]
    file_da_processare = [f for f in tutti if f.suffix.lower() in FORMATI_SUPPORTATI]

    # Meglio dire cosa si scarta che ignorarlo in silenzio.
    # "~$..." sono i file temporanei che Office crea mentre un documento e' aperto.
    for f in tutti:
        estensione = f.suffix.lower()
        if estensione in FORMATI_OBSOLETI:
            print(f"[!] {f.name}: non letto - {FORMATI_OBSOLETI[estensione]}")
        elif estensione not in FORMATI_SUPPORTATI and not f.name.startswith("~$"):
            print(f"[i] {f.name}: formato {estensione or '(nessuno)'} non gestito, ignorato")
    file_da_processare = [f for f in file_da_processare if not f.name.startswith("~$")]

    if not file_da_processare:
        print(f"[!] Nessun documento trovato in {CARTELLA_DOCUMENTI}")
        return

    punti_totali = 0

    limite_token = modello.max_seq_length

    for percorso in file_da_processare:
        # Un file rotto non deve fermare l'indicizzazione di tutti gli altri.
        try:
            testo = leggi_documento(percorso)
        except Exception as errore:
            print(f"[!] {percorso.name}: impossibile leggerlo ({type(errore).__name__}: {errore})")
            continue

        if not testo.strip():
            print(f"[!] {percorso.name}: nessun testo estratto (PDF scansionato? servira' OCR)")
            continue

        pezzi = spezza_in_chunk(testo)

        # --- Trasformo i pezzi in vettori (questa e' l'operazione pesante).
        # Passo tutta la lista in una volta: sentence-transformers li elabora
        # in batch, molto piu' veloce che uno alla volta.
        testi_con_prefisso = [PREFISSO_DOCUMENTO + p for p in pezzi]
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
            id_punto = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{percorso.name}:{indice}"))

            punti.append(PointStruct(
                id=id_punto,
                vector=vettore.tolist(),
                payload={
                    "testo": pezzo,
                    "fonte": percorso.name,
                    "indice_chunk": indice,
                },
            ))

        # Prima cancello TUTTI i chunk esistenti di questo file, poi inserisco i
        # nuovi. Gli ID deterministici bastavano a sovrascrivere, ma se il file
        # si accorciava (o cambiava il chunker) i chunk in eccesso restavano
        # orfani e continuavano a comparire nelle risposte.
        client.delete(
            collection_name=NOME_COLLECTION,
            points_selector=FilterSelector(filter=Filter(must=[
                FieldCondition(key="fonte", match=MatchValue(value=percorso.name))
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
        print(f"[+] {percorso.name}: {len(pezzi)} chunk indicizzati{avviso}")

    print(f"\n[OK] Indicizzazione completata: {punti_totali} chunk totali in Qdrant.")
    print(f"     Controlla su http://localhost:6333/dashboard#/collections/{NOME_COLLECTION}")


if __name__ == "__main__":
    main()
