"""
LA PIPELINE RAG COMPLETA: retrieval + generazione
=================================================
Unisce tutto quello costruito finora e aggiunge l'ultimo pezzo, l'LLM.

    domanda
       |-- bi-encoder ------> 20 candidati da Qdrant
       |-- cross-encoder ---> riordino
       |-- soglia ----------> se nessuno passa, NON si chiama l'LLM
       |-- espansione ------> documento intero, o chunk trovati + vicini
       |-- prompt ----------> system + documenti + domanda, concatenati
       |-- LLM -------------> risposta in streaming

Il punto architetturale: l'LLM viene raggiunto tramite un'API OpenAI-compatible.
Lo stesso identico codice funziona con llama.cpp (qui, in CPU), con vLLM (sul
server con GPU) e con OpenAI. Cambia solo BASE_URL.

Uso:  python ingestion/rag.py "quanto costa un quadro QE-500 per un rivenditore?"
"""

import os
import sys

# search (che a sua volta importa modelli) va importato PRIMA di
# sentence_transformers: imposta la modalita' offline e carica il .env.
from search import (
    NOME_MODELLO_EMBEDDING,
    NOME_MODELLO_RERANKER,
    QDRANT_URL,
    SOGLIA_RILEVANZA,
    FINALI,
    descrivi_analisi,
    espandi_contesto,
    recupera_con_regole,
    registra_domanda,
)
from modelli import percorso_modello  # noqa: E402

from openai import OpenAI  # noqa: E402
from qdrant_client import QdrantClient  # noqa: E402
from sentence_transformers import CrossEncoder, SentenceTransformer  # noqa: E402

# Indirizzo del server llama.cpp (container "llm" del docker-compose).
# Su un server con GPU qui ci sarebbe vLLM, sulla stessa rotta /v1: cambia solo
# questo indirizzo, non il codice.
BASE_URL = os.getenv("LLM_URL", "http://localhost:8080/v1")

# llama.cpp ignora il nome del modello (serve quello caricato all'avvio), ma il
# client OpenAI pretende che il campo ci sia.
NOME_MODELLO_LLM = os.getenv("NOME_MODELLO_LLM", "qwen3-4b-instruct")

# 0 = deterministico, sceglie sempre il token piu' probabile.
# Per un assistente aziendale e' la scelta giusta: non vuoi che la stessa
# domanda sullo stesso listino dia due risposte diverse.
TEMPERATURA = float(os.getenv("TEMPERATURA", "0.0"))

# Tetto ai token generati, per non restare appesi su risposte fiume.
MAX_TOKEN = int(os.getenv("MAX_TOKEN", "1000"))

# Le istruzioni di sistema. Queste tre regole sono cio' che separa un assistente
# aziendale affidabile da un generatore di testo plausibile.
SYSTEM_PROMPT = """Sei l'assistente documentale interno di un'azienda.

REGOLE INDEROGABILI:
1. Rispondi ESCLUSIVAMENTE sulla base dei documenti riportati sotto.
   Non usare conoscenze tue: se un dato non e' nei documenti, non esiste.
2. Se i documenti non contengono l'informazione richiesta, dillo apertamente.
   Non dedurre, non stimare, non inventare numeri, prezzi, date o riferimenti.
3. Cita SEMPRE la fonte tra parentesi quadre dopo ogni affermazione,
   nel formato [nome_file.estensione].

Se la domanda richiede un calcolo, mostra i passaggi.
Rispondi in italiano, in modo conciso e professionale utile per il dipendente."""


def costruisci_prompt(domanda: str, estratti: list[dict]) -> str:
    """
    Assembla il messaggio utente: pezzi di documento + domanda.

    `estratti` arriva da espandi_contesto: un elemento per documento, gia' con i
    chunk vicini uniti e la sovrapposizione tolta.

    Non c'e' nessuna API speciale per il RAG: e' concatenazione di stringhe.
    Tutta la "magia" sta in cosa ci metti dentro e in che ordine.
    """
    blocchi = []
    for estratto in estratti:
        # Il nome del file resta da solo tra quadre: e' il formato che il system
        # prompt chiede di usare nelle citazioni. La descrizione dice all'LLM se
        # sta leggendo tutto il documento o solo una parte.
        blocchi.append(
            f"[{estratto['fonte']}] ({estratto['descrizione']})\n{estratto['testo']}"
        )

    documenti = "\n\n---\n\n".join(blocchi)

    return f"""=== DOCUMENTI AZIENDALI ===

{documenti}

=== DOMANDA ===

{domanda}"""


def rispondi(domanda: str) -> None:
    print("[.] Carico i modelli di retrieval...")
    embedder = SentenceTransformer(percorso_modello(NOME_MODELLO_EMBEDDING))
    reranker = CrossEncoder(percorso_modello(NOME_MODELLO_RERANKER))
    qdrant = QdrantClient(url=QDRANT_URL)

    # --- RETRIEVAL (identico a search.py: e' la stessa funzione)
    riordinati, analisi = recupera_con_regole(domanda, embedder, reranker, qdrant)
    print(descrivi_analisi(analisi))
    if not riordinati:
        print("Collection vuota: lancia prima ingest.py")
        return

    rilevanti = [(p, s) for p, s in riordinati if s >= SOGLIA_RILEVANZA][:FINALI]

    print(f"\nDOMANDA: {domanda}")
    print("=" * 78)

    # --- IL CANCELLO ANTI-ALLUCINAZIONE
    # Se nessun chunk supera la soglia, l'LLM non viene proprio interpellato.
    # E' piu' solido che chiedergli di non inventare: non gli si da' la parola.
    if not rilevanti:
        print("\nNessun documento pertinente (miglior punteggio: "
              f"{riordinati[0][1]:+.4f}).")
        print("L'LLM non viene interrogato.\n")
        print("RISPOSTA: Non ho trovato informazioni su questo argomento "
              "nei documenti aziendali.")
        return

    print(f"\nTrovati: {len(rilevanti)} chunk sopra soglia")
    for punto, punteggio in rilevanti:
        print(f"  [{punteggio:.4f}] {punto.payload['fonte']} "
              f"#{punto.payload['indice_chunk']}")

    # --- ESPANSIONE: dai chunk trovati ai pezzi di documento da far leggere
    estratti = espandi_contesto(rilevanti, qdrant)
    print("\nPassati all'LLM:")
    for estratto in estratti:
        print(f"  {estratto['fonte']}: {estratto['descrizione']} "
              f"({len(estratto['testo'])} caratteri)")

    # --- COSTRUZIONE DEL PROMPT
    prompt_utente = costruisci_prompt(domanda, estratti)
    caratteri = len(SYSTEM_PROMPT) + len(prompt_utente)
    print(f"\nPrompt: ~{caratteri} caratteri (~{caratteri // 4} token)")

    # --- CHIAMATA ALL'LLM
    # api_key e' obbligatoria per il client ma llama.cpp non la controlla:
    # il server gira in locale, dietro il tuo firewall.
    client = OpenAI(base_url=BASE_URL, api_key="non-serve-in-locale")

    print("\n" + "-" * 78)
    print("RISPOSTA:\n")

    try:
        flusso = client.chat.completions.create(
            model=NOME_MODELLO_LLM,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt_utente},
            ],
            temperature=TEMPERATURA,
            max_tokens=MAX_TOKEN,
            stream=True,   # token per token, cosi' non aspetti la fine
        )

        for pezzo in flusso:
            testo = pezzo.choices[0].delta.content
            if testo:
                print(testo, end="", flush=True)
        print("\n")

    except Exception as errore:
        print(f"\n[!] Non riesco a contattare l'LLM su {BASE_URL}")
        print(f"    {type(errore).__name__}: {errore}")
        print("\n    Controlla che il container sia acceso:")
        print("      docker compose ps")
        print("      docker compose up -d llm")
        print("      docker compose logs -f llm    (il caricamento richiede un po')")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Uso: python ingestion/rag.py "la tua domanda"')
        sys.exit(1)

    testo_domanda = " ".join(sys.argv[1:])
    registra_domanda(testo_domanda)
    rispondi(testo_domanda)
