"""
TEST DEL RETRIEVAL A DUE STADI (senza LLM)
==========================================
Stadio 1 - BI-ENCODER (veloce, impreciso):
    la domanda diventa un vettore, Qdrant restituisce i N candidati piu' vicini.
    Costo: 1 forward pass + una ricerca su indice HNSW. Scala a milioni di chunk.

Stadio 2 - CROSS-ENCODER (lento, preciso):
    ogni candidato viene riletto INSIEME alla domanda e riceve un nuovo punteggio.
    Costo: 1 forward pass per candidato. Applicabile solo a una lista corta.

Lo script stampa entrambi i punteggi e come cambia la classifica, per rendere
visibile cosa aggiunge il secondo stadio.

Uso:  python ingestion/search.py "qual e' il prezzo del quadro industriale?"
"""

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from qdrant_client import QdrantClient
from sentence_transformers import CrossEncoder, SentenceTransformer

RADICE = Path(__file__).parent.parent

# --- Carica la configurazione da .env, se c'e'.
# Questo file e' importato da TUTTI gli altri (ingest, rag, backend), quindi
# basta caricarlo qui perche' valga ovunque.
#
# Precedenza, dalla piu' forte alla piu' debole:
#   1. variabile d'ambiente gia' impostata nel terminale  (override=False lo rispetta)
#   2. valore scritto nel file .env
#   3. valore di default indicato qui sotto in os.getenv(...)
#
# Cosi' .env e' la configurazione stabile della macchina, e la riga di comando
# resta disponibile per una prova al volo senza toccare il file.
load_dotenv(RADICE / ".env", override=False)

# Storico delle domande poste: lo scrive search.py, lo rilegge visualizza.py.
STORICO = RADICE / "data" / "storico_domande.txt"

# ---------------------------------------------------------------------------
# MODELLI
# ---------------------------------------------------------------------------
# Sovrascrivibili da variabile d'ambiente, per provare un modello senza toccare
# il codice:
#     $env:MODELLO_EMBEDDING = "BAAI/bge-m3"
#     python ingestion\ingest.py
#
# ATTENZIONE: cambiare l'embedding richiede di RICREARE la collection (la
# dimensione dei vettori e' fissata alla creazione) e reindicizzare tutto.
# ingest.py se ne accorge e te lo dice.
NOME_MODELLO_EMBEDDING = os.getenv(
    "MODELLO_EMBEDDING", "intfloat/multilingual-e5-small")

# Il cross-encoder e' un modello a se': non produce vettori, produce un
# punteggio di rilevanza per ogni coppia (domanda, testo).
# "bge-reranker-base" NON e' multilingua (inglese/cinese): su italiano produce
# ranking casuali. "v2-m3" (568M) e' la versione multilingua.
# Cambiarlo NON richiede reindicizzazione, ma impone di ritarare SOGLIA_RILEVANZA:
# reranker diversi usano scale di punteggio diverse.
NOME_MODELLO_RERANKER = os.getenv(
    "MODELLO_RERANKER", "BAAI/bge-reranker-v2-m3")

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")

# Il nome della collection include il modello: cambiando embedding si ottiene
# una collection diversa invece di un conflitto di dimensioni. Cosi' puoi anche
# tenere due indici affiancati e confrontarli.
NOME_COLLECTION = os.getenv(
    "COLLECTION",
    "doc_" + NOME_MODELLO_EMBEDDING.split("/")[-1].replace(".", "_").replace("-", "_"),
)

# --- Prefissi obbligatori, dipendono dalla FAMIGLIA del modello.
# I modelli E5 sono addestrati con "query: " davanti alle domande e "passage: "
# davanti ai documenti: ometterli peggiora sensibilmente la ricerca.
# bge-m3, gte e la maggior parte degli altri NON li vogliono.
PREFISSI = {
    "e5": ("query: ", "passage: "),
}


def prefissi_per(nome_modello: str) -> tuple[str, str]:
    """Restituisce (prefisso_domanda, prefisso_documento) per il modello dato."""
    for famiglia, coppia in PREFISSI.items():
        if famiglia in nome_modello.lower():
            return coppia
    return ("", "")


PREFISSO_DOMANDA, PREFISSO_DOCUMENTO = prefissi_per(NOME_MODELLO_EMBEDDING)

# Quanti candidati chiedere al bi-encoder. Deve essere abbondante: e' il bacino
# da cui il reranker pesca. Se il chunk giusto non entra qui, e' perso per sempre
# (il reranker puo' riordinare, non puo' recuperare cio' che non ha ricevuto).
CANDIDATI = int(os.getenv("CANDIDATI", "20"))

# Quanti chunk sopravvivono al reranking e finiranno nel prompt dell'LLM.
FINALI = int(os.getenv("FINALI", "5"))

# Soglia minima di rilevanza: sotto questo valore il chunk viene buttato anche
# se e' tra i primi cinque. E' il meccanismo ANTI-ALLUCINAZIONE: se nessun chunk
# la supera, l'LLM non va nemmeno interrogato e si risponde "non trovato".
#
# Il valore va tarato sui dati reali del cliente. Su questi documenti il chunk
# corretto prende ~0.84 e tutti gli altri stanno sotto 0.01, quindi 0.1 separa
# con ampio margine. Alzarla = piu' precisione ma rischio di non rispondere a
# domande legittime; abbassarla = piu' rumore nel prompt.
SOGLIA_RILEVANZA = float(os.getenv("SOGLIA_RILEVANZA", "0.1"))


def recupera(domanda: str, embedder, reranker, client) -> list:
    """
    Retrieval a due stadi. Restituisce TUTTI i candidati riordinati dal
    cross-encoder, come lista di coppie (punto_qdrant, punteggio_rerank),
    dal piu' rilevante al meno rilevante. Non applica la soglia e non stampa:
    quelle sono decisioni di chi chiama.

    Usata sia da questo script (che mostra i punteggi) sia da rag.py
    (che costruisce il prompt per l'LLM).
    """
    # --- STADIO 1: ricerca vettoriale
    vettore_domanda = embedder.encode(PREFISSO_DOMANDA + domanda).tolist()

    candidati = client.query_points(
        collection_name=NOME_COLLECTION,
        query=vettore_domanda,
        limit=CANDIDATI,
        with_payload=True,
    ).points

    if not candidati:
        return []

    # --- STADIO 2: reranking
    # Costruisco le coppie (domanda, testo_del_chunk). Il testo lo prendo dal
    # payload: il vettore a questo punto ha esaurito il suo compito e viene
    # scartato. Il cross-encoder legge il TESTO, non i numeri.
    coppie = [(domanda, punto.payload["testo"]) for punto in candidati]

    # Un forward pass per coppia, elaborati in batch.
    punteggi = reranker.predict(coppie)

    return sorted(zip(candidati, punteggi), key=lambda c: c[1], reverse=True)


def cerca(domanda: str) -> None:
    embedder = SentenceTransformer(NOME_MODELLO_EMBEDDING)
    reranker = CrossEncoder(NOME_MODELLO_RERANKER)
    client = QdrantClient(url=QDRANT_URL)

    riordinati = recupera(domanda, embedder, reranker, client)

    if not riordinati:
        print("Nessun risultato. Hai lanciato ingest.py prima di questo script?")
        return

    # Posizione assegnata dal bi-encoder, per mostrare come cambia la classifica.
    # I candidati arrivano gia' riordinati dal reranker, quindi ricostruisco
    # l'ordine originale ordinando per lo score del coseno.
    per_coseno = sorted(riordinati, key=lambda c: c[0].score, reverse=True)
    posizione_bi = {p.id: i for i, (p, _) in enumerate(per_coseno, start=1)}

    candidati = riordinati

    # ------------------------------------------------------------------
    # OUTPUT
    # ------------------------------------------------------------------
    # Applico la soglia PRIMA di tagliare a FINALI: puo' capitare che passino
    # meno di 5 chunk, ed e' corretto cosi'. Meglio due chunk pertinenti che
    # cinque di cui tre irrilevanti, che l'LLM leggerebbe comunque.
    rilevanti = [(p, s) for p, s in riordinati if s >= SOGLIA_RILEVANZA][:FINALI]

    print(f"\nDOMANDA: {domanda}")
    print(f"Bi-encoder: {len(candidati)} candidati  ->  "
          f"rerank >= {SOGLIA_RILEVANZA}: {len(rilevanti)} chunk")
    print("=" * 78)

    if not rilevanti:
        print("\nNessun chunk supera la soglia di rilevanza.")
        print("In produzione: NON si interroga l'LLM, si risponde")
        print('"Non ho trovato informazioni su questo argomento nei documenti aziendali."')
        print(f"\n(miglior punteggio ottenuto: {riordinati[0][1]:+.4f})")
        return

    for nuova_posizione, (punto, punteggio_rerank) in enumerate(rilevanti, start=1):
        vecchia_posizione = posizione_bi[punto.id]

        # Segnalo lo spostamento in classifica: e' l'effetto del reranker.
        if vecchia_posizione == nuova_posizione:
            movimento = "="
        elif vecchia_posizione > nuova_posizione:
            movimento = f"salito da #{vecchia_posizione}"
        else:
            movimento = f"sceso da #{vecchia_posizione}"

        print(f"\n[{nuova_posizione}] rerank={punteggio_rerank:+.4f}   "
              f"coseno={punto.score:.4f}   ({movimento})")
        print(f"    fonte: {punto.payload['fonte']}  chunk #{punto.payload['indice_chunk']}")
        print("-" * 78)

        testo = punto.payload["testo"]
        print(testo[:350] + ("..." if len(testo) > 350 else ""))

    # Mostro anche cosa e' stato ESCLUSO: e' li' che si vede il valore del
    # reranker, perche' sono i chunk che il coseno aveva promosso per errore.
    esclusi = [(p, s) for p, s in riordinati if s < SOGLIA_RILEVANZA]
    if esclusi:
        print("\n" + "=" * 78)
        print(f"SOTTO SOGLIA ({SOGLIA_RILEVANZA}) - il coseno li teneva in lista:")
        for punto, punteggio_rerank in esclusi:
            print(f"  rerank={punteggio_rerank:+.4f}  coseno={punto.score:.4f}  "
                  f"<- era #{posizione_bi[punto.id]}  "
                  f"{punto.payload['fonte']} #{punto.payload['indice_chunk']}")


def registra_domanda(domanda: str) -> None:
    """
    Appende la domanda a uno storico su file.

    Serve perche' script diversi sono processi diversi: search.py non ha modo di
    comunicare a visualizza.py cosa gli hai chiesto. Il file e' lo stato
    condiviso minimo tra le due esecuzioni.
    (Nel backend questo ruolo lo svolgera' Postgres, insieme a utente, sessione
    e cronologia della conversazione.)
    """
    STORICO.parent.mkdir(parents=True, exist_ok=True)
    with STORICO.open("a", encoding="utf-8") as f:
        f.write(domanda.strip() + "\n")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Uso: python ingestion/search.py "la tua domanda"')
        sys.exit(1)

    testo_domanda = " ".join(sys.argv[1:])
    registra_domanda(testo_domanda)
    cerca(testo_domanda)
