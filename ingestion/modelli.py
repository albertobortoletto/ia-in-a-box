"""
DOVE STANNO I MODELLI, E PERCHE' NESSUNO CONTATTA HUGGINGFACE
=============================================================
I modelli si caricano da una CARTELLA LOCALE, mai per nome.

    SentenceTransformer("intfloat/multilingual-e5-small")
        -> e' un nome: la libreria lo risolve su HuggingFace (rete)

    SentenceTransformer("C:/Users/mocha/dev/models/intfloat--multilingual-e5-small")
        -> e' una cartella: la libreria legge i file e basta (nessuna rete)

L'unico programma autorizzato a usare internet e' scarica_modelli.py, da
eseguire UNA volta durante l'installazione. Tutto il resto funziona a macchina
scollegata.

IMPORTANTE: questo modulo va importato PRIMA di sentence_transformers e
transformers. Le variabili HF_HUB_OFFLINE e TRANSFORMERS_OFFLINE vengono lette
da quelle librerie al momento del loro import: impostarle dopo non serve.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

RADICE = Path(__file__).parent.parent

# Configurazione della macchina. override=False: una variabile gia' impostata
# nel terminale vince sul file .env.
load_dotenv(RADICE / ".env", override=False)

# --- Offline per default. setdefault: se qualcuno le imposta esplicitamente a
# "0" (lo fa scarica_modelli.py) il suo valore viene rispettato.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

# Tutti i modelli (embedding, reranker e il GGUF dell'LLM) stanno qui.
# E' la stessa cartella che docker-compose monta dentro il container llm.
CARTELLA_MODELLI = Path(os.getenv("CARTELLA_MODELLI", str(Path.home() / "dev" / "models")))

# La radice dei documenti da indicizzare. Viene letta RICORSIVAMENTE: le
# sottocartelle sono contesto prezioso (Clienti/Bianchi Costruzioni/2026/...),
# non un ostacolo.
# Presso un cliente qui ci sara' la sua cartella di rete, es.
#     CARTELLA_DOCUMENTI=//server/Condivisi/Documenti
# La usano ingest.py (per leggere) e il backend (per riconsegnare gli originali):
# deve essere LA STESSA, altrimenti i link nelle risposte non funzionano.
CARTELLA_DOCUMENTI = Path(
    os.getenv("CARTELLA_DOCUMENTI", str(RADICE / "data" / "documenti_test")))


def cartella_locale(nome: str) -> Path:
    """
    Da identificatore HuggingFace a cartella su disco.
        "BAAI/bge-reranker-v2-m3"  ->  <CARTELLA_MODELLI>/BAAI--bge-reranker-v2-m3
    Il "/" diventa "--" per non creare sottocartelle annidate.
    """
    return CARTELLA_MODELLI / nome.replace("/", "--")


def percorso_modello(nome: str) -> str:
    """
    Restituisce il percorso locale del modello, o si ferma con un messaggio
    chiaro se non e' stato scaricato.

    Fermarsi e' voluto: senza questo controllo la libreria tenterebbe di
    risolvere il nome su internet, e su una macchina isolata fallirebbe con
    un errore di rete incomprensibile.
    """
    cartella = cartella_locale(nome)
    if not (cartella / "config.json").exists():
        raise SystemExit(
            f"\n[!] Modello non trovato in locale: {nome}\n"
            f"    Cercato in: {cartella}\n\n"
            f"    Va scaricato una volta, con la macchina connessa a internet:\n"
            f"      python ingestion\\scarica_modelli.py\n"
        )
    return str(cartella)
