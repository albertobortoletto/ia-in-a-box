"""
BACKEND HTTP
============
Trasforma gli script da riga di comando in un servizio che resta acceso.

La differenza con rag.py non e' nella logica (e' identica, viene riusata), ma
nel CICLO DI VITA:

    rag.py         nasce -> carica 2,7 GB di modelli -> risponde -> muore
    questo server  nasce -> carica 2,7 GB di modelli -> risponde, risponde, ...

I 16 secondi di avvio si pagano una volta sola invece che a ogni domanda, e piu'
utenti possono interrogarlo insieme dai loro browser.

Avvio:  python backend/main.py
        poi apri http://localhost:8000
"""

import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel
from qdrant_client import QdrantClient

# Riuso la logica gia' scritta e collaudata invece di riscriverla.
sys.path.insert(0, str(Path(__file__).parent.parent / "ingestion"))
from rag import (  # noqa: E402
    BASE_URL,
    MAX_TOKEN,
    NOME_MODELLO_LLM,
    SYSTEM_PROMPT,
    TEMPERATURA,
    costruisci_prompt,
)
from search import (  # noqa: E402
    BUDGET_CONTESTO,
    CANDIDATI,
    DOCUMENTO_INTERO_MAX_CHUNK,
    FINALI,
    NOME_COLLECTION,
    NOME_MODELLO_EMBEDDING,
    NOME_MODELLO_RERANKER,
    QDRANT_URL,
    SOGLIA_RILEVANZA,
    VICINI,
    espandi_contesto,
    recupera,
)
from modelli import CARTELLA_DOCUMENTI, CARTELLA_MODELLI, percorso_modello  # noqa: E402

# Dopo search/modelli: la modalita' offline e' gia' impostata.
from sentence_transformers import CrossEncoder, SentenceTransformer  # noqa: E402

# La cartella servita sulla radice "/". Dentro deve esserci index.html: con
# html=True il server lo restituisce quando si chiede una cartella.
# L'URL rispecchia la struttura del disco: se il file sta in static/frontend/,
# e STATICI punta a static/, la pagina finisce su /frontend/ e "/" da' 404.
STATICI = Path(__file__).parent / "static" / "frontend"

# I documenti indicizzati arrivano da modelli.py (CARTELLA_DOCUMENTI nel .env):
# deve essere la STESSA cartella usata da ingest.py, sottocartelle comprese.
# E' l'UNICA cartella da cui il backend consegna file.

# Formati che il browser sa mostrare da solo.
TIPI_VISUALIZZABILI = {
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".csv": "text/plain; charset=utf-8",
    ".pdf": "application/pdf",
}
# Formati che vanno scaricati e aperti con il programma giusto.
TIPI_DA_SCARICARE = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

# Qui vivono i modelli per tutta la durata del processo. E' l'intero punto del
# backend: caricati una volta all'avvio, riusati da ogni richiesta.
RISORSE: dict = {}


LARGHEZZA = 76


def _riga(etichetta: str, valore: str, nota: str = "") -> None:
    print(f"  {etichetta:<22}{valore}{('   ' + nota) if nota else ''}")


def stampa_configurazione(secondi: float) -> None:
    """
    Stampa all'avvio tutta la configurazione attiva e lo stato dei servizi.

    Serve a diagnosticare: quando dal cliente "il sistema non trova piu' niente",
    questo blocco nei log dice subito se qualcuno ha cambiato modello, alzato la
    soglia o puntato a una collection sbagliata. Senza, si indovina.
    """
    avvisi = []

    print("\n" + "=" * LARGHEZZA)
    print("  ia-in-a-box  |  configurazione attiva")
    print("=" * LARGHEZZA)

    file_env = Path(__file__).parent.parent / ".env"
    _riga("file .env", str(file_env) if file_env.exists() else "assente",
          "" if file_env.exists() else "<- si usano i valori di default")

    # --- modelli
    print("\n  MODELLI")
    dim = RISORSE["embedder"].get_sentence_embedding_dimension()
    _riga("  embedding", NOME_MODELLO_EMBEDDING, f"({dim} dimensioni)")
    _riga("  reranker", NOME_MODELLO_RERANKER)
    _riga("  cartella", str(CARTELLA_MODELLI), "(caricati da disco, non per nome)")

    # Il nome vero del modello caricato lo sa solo il server LLM: glielo chiedo,
    # invece di fidarmi di quello che c'e' scritto nel .env.
    try:
        modelli = RISORSE["llm"].models.list()
        nome_llm = modelli.data[0].id if modelli.data else "?"
        llm_ok = True
    except Exception:
        nome_llm, llm_ok = "non raggiungibile", False
    _riga("  LLM", nome_llm)

    # --- retrieval
    print("\n  RETRIEVAL")
    try:
        info = RISORSE["qdrant"].get_collection(NOME_COLLECTION)
        n_chunk, dim_coll, qdrant_ok = info.points_count, info.config.params.vectors.size, True
    except Exception:
        n_chunk, dim_coll, qdrant_ok = 0, None, False

    if qdrant_ok:
        _riga("  collection", NOME_COLLECTION, f"({n_chunk} chunk)")
        if dim_coll != dim:
            avvisi.append(f"la collection ha vettori da {dim_coll} dim ma il modello "
                          f"ne produce {dim}: reindicizza")
        if n_chunk == 0:
            avvisi.append("la collection e' vuota: esegui ingest.py")
    else:
        _riga("  collection", f"{NOME_COLLECTION} (non raggiungibile)")

    _riga("  documenti", str(CARTELLA_DOCUMENTI),
          "(sottocartelle comprese)" if CARTELLA_DOCUMENTI.is_dir() else "<- CARTELLA ASSENTE")
    _riga("  candidati -> finali", f"{CANDIDATI} -> {FINALI}")
    _riga("  soglia rilevanza", str(SOGLIA_RILEVANZA))
    _riga("  espansione", f"intero fino a {DOCUMENTO_INTERO_MAX_CHUNK} chunk, "
          f"altrimenti +-{VICINI} vicini", f"(max {BUDGET_CONTESTO} caratteri)")
    if SOGLIA_RILEVANZA > 0.5:
        avvisi.append(f"soglia {SOGLIA_RILEVANZA} molto alta: rischio di non "
                      "rispondere a domande legittime")
    if SOGLIA_RILEVANZA <= 0:
        avvisi.append("soglia <= 0: la difesa anti-allucinazione e' DISATTIVATA")

    # --- generazione
    print("\n  GENERAZIONE")
    _riga("  temperatura", str(TEMPERATURA),
          "(deterministico)" if TEMPERATURA == 0 else "<- risposte non riproducibili")
    _riga("  max token", str(MAX_TOKEN))
    if TEMPERATURA > 0:
        avvisi.append(f"temperatura {TEMPERATURA}: la stessa domanda puo' dare "
                      "risposte diverse")

    # --- servizi
    print("\n  SERVIZI")
    _riga("  Qdrant", QDRANT_URL, "OK" if qdrant_ok else "NON RAGGIUNGIBILE")
    _riga("  LLM", BASE_URL, "OK" if llm_ok else "NON RAGGIUNGIBILE")
    if not qdrant_ok or not llm_ok:
        avvisi.append("un servizio non risponde: controlla `docker compose ps`")

    # --- modalita' offline
    offline = os.getenv("HF_HUB_OFFLINE") == "1"
    print()
    _riga("modalita' offline", "SI" if offline else "NO",
          "(nessun contatto con HuggingFace)" if offline
          else "<- qualcuno ha forzato HF_HUB_OFFLINE=0")

    if avvisi:
        print("\n  " + "-" * (LARGHEZZA - 4))
        for a in avvisi:
            print(f"  [!] {a}")

    print("\n" + "=" * LARGHEZZA)
    host = os.getenv("BACKEND_HOST", "127.0.0.1")
    indirizzo = "localhost" if host in ("127.0.0.1", "0.0.0.0") else host
    print(f"  pronto in {secondi:.1f}s  ->  http://{indirizzo}:{os.getenv('BACKEND_PORT', '8000')}")
    print("=" * LARGHEZZA + "\n")


@asynccontextmanager
async def ciclo_di_vita(app: FastAPI):
    """
    Eseguito una volta all'avvio (prima dello yield) e una volta allo
    spegnimento (dopo). E' il posto giusto per cio' che costa caro e va fatto
    una volta sola.
    """
    print("[.] Carico i modelli (una volta sola)...")
    t = time.perf_counter()

    RISORSE["embedder"] = SentenceTransformer(percorso_modello(NOME_MODELLO_EMBEDDING))
    RISORSE["reranker"] = CrossEncoder(percorso_modello(NOME_MODELLO_RERANKER))
    RISORSE["qdrant"] = QdrantClient(url=QDRANT_URL)
    RISORSE["llm"] = OpenAI(base_url=BASE_URL, api_key="non-serve-in-locale")

    stampa_configurazione(time.perf_counter() - t)
    yield                       # <-- da qui in poi il server serve le richieste
    RISORSE.clear()


# La documentazione automatica dell'API (/docs, /redoc, /openapi.json) e' utile
# in sviluppo e quando un cliente chiede un'integrazione col suo gestionale.
# Di default e' SPENTA: su una macchina consegnata non c'e' ragione di esporre
# rotte e formati a chiunque apra il browser.
#   DOCS_API=1  nel .env per riattivarla.
DOCS_ATTIVE = os.getenv("DOCS_API", "0") == "1"

app = FastAPI(
    title="ia-in-a-box",
    lifespan=ciclo_di_vita,
    docs_url="/docs" if DOCS_ATTIVE else None,
    redoc_url="/redoc" if DOCS_ATTIVE else None,
    openapi_url="/openapi.json" if DOCS_ATTIVE else None,
)


class RichiestaDomanda(BaseModel):
    """
    Descrive la FORMA del JSON che il frontend deve mandare: {"testo": "..."}.

    Non e' la domanda: e' lo stampo che dice com'e' fatta una domanda valida.
    FastAPI lo usa per validare il corpo della richiesta PRIMA di eseguire la
    funzione. Se arriva altro, il client riceve un errore 422 e il nostro codice
    non parte nemmeno.
    """
    testo: str


@app.get("/api/salute")
def salute():
    """Il frontend la chiama all'apertura per sapere se i servizi rispondono."""
    stato = {"modelli": bool(RISORSE), "qdrant": False, "llm": False, "chunk": 0}
    try:
        info = RISORSE["qdrant"].get_collection(NOME_COLLECTION)
        stato["qdrant"] = True
        stato["chunk"] = info.points_count
    except Exception:
        pass
    try:
        RISORSE["llm"].models.list()
        stato["llm"] = True
    except Exception:
        pass
    return stato


@app.post("/api/domanda")
def gestisci_domanda(richiesta: RichiestaDomanda):
    """
    Eseguita UNA VOLTA per ogni domanda inviata dal frontend.

    Nessuno la chiama esplicitamente nel codice: e' uvicorn a invocarla, perche'
    il decoratore qui sopra l'ha registrata all'indirizzo /api/domanda.

    Stessa pipeline di rag.py, ma la risposta viene spedita al browser man mano
    che l'LLM la genera (streaming), invece di farlo aspettare fino alla fine.
    """

    def genera():
        testo = richiesta.testo.strip()
        if not testo:
            yield "Domanda vuota."
            return

        # --- RETRIEVAL (la funzione condivisa con search.py e rag.py)
        riordinati = recupera(
            testo, RISORSE["embedder"], RISORSE["reranker"], RISORSE["qdrant"]
        )
        if not riordinati:
            yield "Nessun documento indicizzato: esegui prima ingest.py."
            return

        rilevanti = [(p, s) for p, s in riordinati if s >= SOGLIA_RILEVANZA][:FINALI]

        # --- CANCELLO ANTI-ALLUCINAZIONE: l'LLM non viene interpellato
        if not rilevanti:
            yield ("Non ho trovato informazioni su questo argomento nei documenti "
                   "aziendali.\n\n(Nessun documento ha superato la soglia di "
                   f"rilevanza di {SOGLIA_RILEVANZA}; il punteggio migliore e' "
                   f"stato {riordinati[0][1]:.4f}.)")
            return

        # Le fonti vanno in fondo come riga separata, cosi' il frontend puo'
        # riconoscerle e mostrarle in modo diverso dal testo della risposta.
        # --- ESPANSIONE: l'LLM legge il documento intero (se corto) o i chunk
        # trovati con i loro vicini, non solo i pezzi scelti dal reranker.
        estratti = espandi_contesto(rilevanti, RISORSE["qdrant"])
        fonti = sorted({e["fonte"] for e in estratti})

        # --- GENERAZIONE
        try:
            flusso = RISORSE["llm"].chat.completions.create(
                model=NOME_MODELLO_LLM,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": costruisci_prompt(testo, estratti)},
                ],
                temperature=TEMPERATURA,
                max_tokens=MAX_TOKEN,
                stream=True,
            )
            for pezzo in flusso:
                frammento = pezzo.choices[0].delta.content
                if frammento:
                    yield frammento

            yield "\n\n___FONTI___" + "|".join(fonti)

        except Exception as errore:
            yield (f"\n\n[errore] Non riesco a contattare l'LLM su {BASE_URL}: "
                   f"{type(errore).__name__}. Controlla `docker compose ps`.")

    # text/plain a pezzi: il browser li riceve man mano, senza attendere la fine.
    return StreamingResponse(genera(), media_type="text/plain; charset=utf-8")


@app.get("/api/documento")
def apri_documento(percorso_relativo: str):
    """
    Consegna il file sorgente citato in una risposta, per permettere all'utente
    di verificarlo di persona.

    Il documento e' identificato dal suo percorso RELATIVO alla cartella dei
    documenti ("Clienti/Bianchi Costruzioni/2026/contratto.pdf"): in un archivio
    vero il solo nome file non basta, di "contratto.pdf" ce ne sono decine.
    Arriva come parametro della query (?percorso_relativo=...) e non dentro
    l'indirizzo, cosi' le "/" non vanno interpretate come rotte diverse.

    ATTENZIONE ALLA SICUREZZA: quel valore arriva dall'esterno e non e'
    affidabile. Senza controlli, una richiesta tipo
        /api/documento?percorso_relativo=../../../Windows/win.ini
    lascerebbe scaricare qualsiasi file del server. Si chiama "path traversal"
    ed e' una delle vulnerabilita' piu' comuni.

    Tripla difesa:
      1. rifiuto i percorsi assoluti e quelli che contengono "..";
      2. risolvo il percorso assoluto e verifico che sia davvero DENTRO la
         cartella dei documenti (il controllo che conta: regge anche a
         codifiche esotiche e ai collegamenti simbolici);
      3. consegno solo file veri (non cartelle, non dispositivi).
    """
    nome = percorso_relativo.replace("\\", "/").strip("/")
    candidato = Path(nome)

    if not nome or ".." in candidato.parts or candidato.is_absolute() or candidato.drive:
        raise HTTPException(status_code=400, detail="Percorso non valido")

    percorso = (CARTELLA_DOCUMENTI / candidato).resolve()

    if not percorso.is_relative_to(CARTELLA_DOCUMENTI.resolve()):
        raise HTTPException(status_code=400, detail="Percorso fuori dalla cartella")

    if not percorso.is_file():
        raise HTTPException(status_code=404, detail=f"Documento non trovato: {nome}")

    # Il tipo di contenuto dipende dal formato. Prima era sempre text/plain, che
    # per un .xlsx o un .docx mostrava byte illeggibili nel browser.
    #   - testo e PDF: il browser li sa mostrare -> "inline", si aprono nella scheda
    #   - Office: il browser non li sa mostrare -> "attachment", si scaricano e
    #     l'utente li apre con Word, Excel o PowerPoint
    estensione = percorso.suffix.lower()
    if estensione in TIPI_VISUALIZZABILI:
        return FileResponse(percorso, media_type=TIPI_VISUALIZZABILI[estensione],
                            content_disposition_type="inline")
    tipo = TIPI_DA_SCARICARE.get(estensione, "application/octet-stream")
    return FileResponse(percorso, media_type=tipo, filename=percorso.name,
                        content_disposition_type="attachment")


# Il frontend viene servito dallo stesso processo: una sola porta da aprire,
# e nessun problema di CORS (origine identica per pagina e API).
app.mount("/", StaticFiles(directory=STATICI, html=True), name="statici")


if __name__ == "__main__":
    import uvicorn

    # 127.0.0.1 = solo questa macchina. E' il default, ed e' il default GIUSTO
    #             finche' non c'e' autenticazione.
    # 0.0.0.0   = tutte le interfacce: i colleghi in ufficio possono collegarsi
    #             a http://<ip-appliance>:8000
    #
    # NON mettere 0.0.0.0 su una macchina consegnata al cliente prima di aver
    # aggiunto l'autenticazione: chiunque sulla rete dell'ufficio (compreso il
    # wi-fi ospiti, se non e' separato) potrebbe leggere tutti i documenti.
    uvicorn.run(
        app,
        host=os.getenv("BACKEND_HOST", "127.0.0.1"),
        port=int(os.getenv("BACKEND_PORT", "8000")),
    )