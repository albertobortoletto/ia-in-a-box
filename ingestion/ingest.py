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

import fitz  # PyMuPDF, per leggere i PDF
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct
from sentence_transformers import SentenceTransformer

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

def leggi_documento(percorso: Path) -> str:
    """Estrae il testo grezzo da un file. Per ora gestisce .txt, .md e .pdf."""
    estensione = percorso.suffix.lower()

    if estensione in (".txt", ".md"):
        return percorso.read_text(encoding="utf-8")

    if estensione == ".pdf":
        # PyMuPDF apre il PDF e ne estrae il testo pagina per pagina.
        # ATTENZIONE: funziona solo con PDF "nativi" (testo selezionabile).
        # Sui PDF scansionati restituisce stringa vuota: li' servira' l'OCR
        # (Docling/Surya), che aggiungeremo piu' avanti.
        documento = fitz.open(percorso)
        pagine = [pagina.get_text() for pagina in documento]
        documento.close()
        return "\n".join(pagine)

    raise ValueError(f"Formato non supportato: {estensione}")


# ----------------------------------------------------------------------------
# STEP 2 - CHUNKING (spezzare il testo in pezzi)
# ----------------------------------------------------------------------------

def spezza_in_chunk(testo: str) -> list[str]:
    """
    Divide il testo in pezzi di ~DIMENSIONE_CHUNK caratteri, senza spezzare
    i paragrafi a meta'.

    Strategia: accumulo paragrafi finche' non raggiungo la dimensione target,
    poi chiudo il chunk e ne apro uno nuovo ripartendo dagli ultimi caratteri
    (sovrapposizione) per non perdere il filo del discorso.
    """
    # Un paragrafo = blocco separato da riga vuota.
    paragrafi = [p.strip() for p in testo.split("\n\n") if p.strip()]

    chunk: list[str] = []
    corrente = ""

    for paragrafo in paragrafi:
        # Se aggiungendo questo paragrafo sforo la dimensione, chiudo il chunk.
        if corrente and len(corrente) + len(paragrafo) > DIMENSIONE_CHUNK:
            chunk.append(corrente.strip())
            # Riparto dalla coda del chunk appena chiuso (sovrapposizione).
            corrente = corrente[-SOVRAPPOSIZIONE:] + "\n\n" + paragrafo
        else:
            corrente = f"{corrente}\n\n{paragrafo}" if corrente else paragrafo

    if corrente.strip():
        chunk.append(corrente.strip())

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

        print(f"[i] Collection '{NOME_COLLECTION}' gia' esistente, la riuso.")
        return

    client.create_collection(
        collection_name=NOME_COLLECTION,
        vectors_config=VectorParams(size=dimensione_vettore, distance=Distance.COSINE),
    )
    print(f"[+] Creata collection '{NOME_COLLECTION}' (vettori da {dimensione_vettore} dim).")


# ----------------------------------------------------------------------------
# MAIN - orchestrazione dell'intera pipeline
# ----------------------------------------------------------------------------

def main() -> None:
    # --- Carico il modello di embedding.
    # La prima volta lo scarica da HuggingFace (~470MB) e lo mette in cache
    # nella home utente; dalle volte successive parte in pochi secondi.
    print(f"[.] Carico il modello '{NOME_MODELLO}' (la prima volta scarica ~470MB)...")
    modello = SentenceTransformer(NOME_MODELLO)
    dimensione_vettore = modello.get_sentence_embedding_dimension()
    print(f"[+] Modello pronto. Produce vettori da {dimensione_vettore} dimensioni.")

    # --- Mi collego a Qdrant (il container Docker).
    client = QdrantClient(url=QDRANT_URL)
    prepara_collection(client, dimensione_vettore)

    # --- Leggo tutti i file supportati nella cartella.
    file_da_processare = [
        f for f in sorted(CARTELLA_DOCUMENTI.iterdir())
        if f.suffix.lower() in (".txt", ".md", ".pdf")
    ]

    if not file_da_processare:
        print(f"[!] Nessun documento trovato in {CARTELLA_DOCUMENTI}")
        return

    punti_totali = 0

    for percorso in file_da_processare:
        testo = leggi_documento(percorso)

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

        client.upsert(collection_name=NOME_COLLECTION, points=punti)
        punti_totali += len(punti)
        print(f"[+] {percorso.name}: {len(pezzi)} chunk indicizzati")

    print(f"\n[OK] Indicizzazione completata: {punti_totali} chunk totali in Qdrant.")
    print(f"     Controlla su http://localhost:6333/dashboard#/collections/{NOME_COLLECTION}")


if __name__ == "__main__":
    main()
