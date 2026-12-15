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

# modelli PRIMA di sentence_transformers: carica il .env e imposta la modalita'
# offline, che le librerie di HuggingFace leggono solo al momento dell'import.
#
# Precedenza della configurazione, dalla piu' forte alla piu' debole:
#   1. variabile d'ambiente gia' impostata nel terminale
#   2. valore scritto nel file .env
#   3. valore di default indicato in os.getenv(...)
sys.path.insert(0, str(Path(__file__).parent))
from modelli import RADICE, percorso_modello  # noqa: E402
import regole  # noqa: E402

from qdrant_client import QdrantClient  # noqa: E402
from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue  # noqa: E402
from sentence_transformers import CrossEncoder, SentenceTransformer  # noqa: E402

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

# --- ESPANSIONE DEL CONTESTO (vedi espandi_contesto)
# Il reranker trova i chunk; all'LLM pero' si passano anche quelli intorno, perche'
# un'informazione puo' essere sparsa su piu' chunk dello stesso documento.
#
# Documenti con al massimo questo numero di chunk (~1200 caratteri l'uno) vengono
# passati INTERI: un CV, un verbale, un listino breve.
DOCUMENTO_INTERO_MAX_CHUNK = int(os.getenv("DOCUMENTO_INTERO_MAX_CHUNK", "6"))
# Nei documenti piu' lunghi si aggiungono, a ogni chunk trovato, questi vicini
# prima e dopo (1 = il precedente e il successivo).
VICINI = int(os.getenv("VICINI", "1"))
# Tetto al testo dei documenti nel prompt, in caratteri. Deve stare nella finestra
# di contesto dell'LLM insieme a system prompt, domanda e risposta:
#     8192 token - 1000 di risposta - ~300 di istruzioni  ->  ~6900 token liberi
#     12000 caratteri di italiano sono ~3500-4000 token: margine ampio.
# Con CONTESTO piu' grande (Mac mini, server) si puo' alzare.
BUDGET_CONTESTO = int(os.getenv("BUDGET_CONTESTO", "12000"))


# Nomi di cartella che non dicono nulla su cosa c'e' dentro: vanno tolti
# dall'intestazione, altrimenti diluiscono il chunk con parole inutili.
# Da estendere sul campo, guardando l'albero del cliente.
CARTELLE_GENERICHE = {
    "documenti", "documenti condivisi", "condivisi", "condivisa", "archivio",
    "archivio generale", "scansioni", "varie", "nuova cartella", "temp", "tmp",
    "da sistemare", "desktop", "download", "downloads", "file", "files",
    "dati", "data", "generale", "materiale",
}

# Quanti livelli di cartella tenere (i piu' vicini al file: sono i piu' specifici).
LIVELLI_PERCORSO = int(os.getenv("LIVELLI_PERCORSO", "3"))


def percorso_leggibile(fonte: str) -> str:
    """
    Da percorso relativo a intestazione leggibile:

        Clienti/Bianchi Costruzioni/2026/Contratti/contratto.pdf
        -> "Clienti > Bianchi Costruzioni > 2026 > Contratti > contratto.pdf"

    In un archivio aziendale LA CARTELLA DICE CIO' CHE IL DOCUMENTO DA' PER
    SCONTATO: il contratto tipo non ripete il nome del cliente, perche' chi lo
    apre sa gia' dove si trova. Il modello no, se non glielo diciamo.

    Misurato su un chunk del contratto tipo (l'ART. 4, che non nomina nessun
    cliente) con la domanda "Che contratto abbiamo con Bianchi Costruzioni?":
        senza intestazione        0.0004
        solo nome file            0.0214
        con il percorso ripulito  0.9155
    e con il cliente SBAGLIATO resta 0.0006: e' informazione, non rumore.
    """
    parti = [p for p in fonte.replace("\\", "/").split("/") if p]
    if not parti:
        return fonte
    cartelle = [p for p in parti[:-1] if p.strip().lower() not in CARTELLE_GENERICHE]
    return " > ".join(cartelle[-LIVELLI_PERCORSO:] + [parti[-1]])


def con_intestazione(fonte: str, testo: str) -> str:
    """
    Il testo di un chunk COME LO LEGGONO I MODELLI (embedding e reranker).

    Un chunk estratto da meta' documento non sa da dove viene: la seconda pagina
    di un CV non ripete il nome della persona, la terza di un contratto non
    ripete il cliente. Il reranker allora, giustamente, non collega quel testo a
    una domanda che nomina la persona o il cliente ("Cosa fa Mario Rossi?").
    Mettendo in testa il nome del documento, ogni chunk porta con se' il contesto.

    Misurato sul CV di prova: miglior punteggio da 0.07 a 0.33.

    L'intestazione NON viene salvata nel payload "testo": l'LLM riceve gia' la
    fonte a parte, e l'utente non deve vederla ripetuta.
    ATTENZIONE: ingest.py e recupera() devono usare la STESSA funzione, e
    cambiarla impone di reindicizzare.
    """
    return f"Documento: {percorso_leggibile(fonte)}\n\n{testo}"


def recupera(domanda: str, embedder, reranker, client) -> list:
    """
    Retrieval a due stadi, con le regole di filtro e autorevolezza (regole.py).
    Restituisce i candidati riordinati dal cross-encoder, come lista di coppie
    (punto_qdrant, punteggio_rerank), dal piu' rilevante al meno rilevante.
    Non applica la soglia e non stampa: quelle sono decisioni di chi chiama.

    Chi vuole sapere QUALI filtri e regole sono stati applicati usa
    recupera_con_regole, che restituisce anche l'analisi.
    """
    riordinati, _ = recupera_con_regole(domanda, embedder, reranker, client)
    return riordinati


def recupera_con_regole(domanda: str, embedder, reranker, client) -> tuple[list, dict]:
    """
    1. analizza la domanda: cliente, anno, tipo di documento che fa fede (R1, R2)
    2. cerca con il filtro piu' stretto; se nulla supera la soglia, allarga:
       prima senza il tipo, poi senza filtri (R4, "mai peggio di prima")
    3. tra le versioni di anni diversi dello stesso documento tiene la piu'
       recente, se la domanda non chiede un anno preciso (R3)

    Se la domanda non nomina nulla di riconoscibile, fa esattamente cio' che
    faceva prima: una ricerca senza filtri, con lo stesso costo.
    """
    voc = regole.vocabolario(client, NOME_COLLECTION, CARTELLE_GENERICHE)
    analisi = regole.analizza(domanda, voc)

    # L'embedding della domanda si calcola una volta sola, anche se si ripiega.
    vettore_domanda = embedder.encode(PREFISSO_DOMANDA + domanda).tolist()

    # I livelli di ripiego, dal piu' stretto al piu' largo, senza doppioni
    # (se la domanda non ha tipo, "con tipo" e "senza tipo" coincidono).
    livelli = []
    for nome, f in [("filtri completi", regole.filtro(analisi)),
                    ("senza tipo di documento", regole.filtro(analisi, con_tipo=False)),
                    ("senza filtri", None)]:
        if all(f != g for _, g in livelli):
            livelli.append((nome, f))

    riordinati, scartati, livello = [], 0, "senza filtri"
    for livello, f in livelli:
        riordinati = _cerca_e_riordina(domanda, vettore_domanda, reranker, client, f)
        riordinati, scartati = regole.solo_versioni_in_vigore(riordinati, analisi, voc)
        if riordinati and riordinati[0][1] >= SOGLIA_RILEVANZA:
            break

    analisi.update({"livello": livello, "versioni_scartate": scartati,
                    "tentativi": [n for n, _ in livelli].index(livello) + 1})
    return riordinati, analisi


def descrivi_analisi(analisi: dict) -> str:
    """Una riga leggibile su cosa e' stato filtrato e perche' (regola R5)."""
    parti = []
    if analisi["entita"]:
        nota = " (nome ambiguo: tutte le corrispondenze)" if analisi["ambigua"] else ""
        parti.append("entita': " + ", ".join(analisi["entita"]) + nota)
    if analisi["anni"]:
        parti.append("anno: " + ", ".join(analisi["anni"]))
    if analisi["tipi"]:
        parti.append("fonte: " + ", ".join(analisi["tipi"]) + f" ({'; '.join(analisi['regole'])})")
    filtri = " | ".join(parti) if parti else "nessun filtro riconosciuto"
    extra = []
    if analisi.get("tentativi", 1) > 1:
        extra.append(f"ripiego: {analisi['livello']}")
    if analisi.get("versioni_scartate"):
        extra.append(f"{analisi['versioni_scartate']} chunk di versioni precedenti scartati")
    return f"[regole] {filtri}" + (f"  ->  {'; '.join(extra)}" if extra else "")


def _cerca_e_riordina(domanda: str, vettore_domanda: list, reranker, client, filtro) -> list:
    """Una ricerca vettoriale (eventualmente filtrata) + il reranking dei candidati."""
    # --- STADIO 1: ricerca vettoriale. Con query_filter, Qdrant esplora solo i
    # punti che soddisfano la condizione: il filtro non si applica DOPO, sui 20
    # risultati, ma DURANTE, su tutto l'archivio.
    candidati = client.query_points(
        collection_name=NOME_COLLECTION,
        query=vettore_domanda,
        query_filter=filtro,
        limit=CANDIDATI,
        with_payload=True,
    ).points

    if not candidati:
        return []

    # --- STADIO 2: reranking
    # Costruisco le coppie (domanda, testo_del_chunk). Il testo lo prendo dal
    # payload: il vettore a questo punto ha esaurito il suo compito e viene
    # scartato. Il cross-encoder legge il TESTO, non i numeri.
    coppie = [
        (domanda, con_intestazione(punto.payload["fonte"], punto.payload["testo"]))
        for punto in candidati
    ]

    # Un forward pass per coppia, elaborati in batch.
    punteggi = reranker.predict(coppie)

    return sorted(zip(candidati, punteggi), key=lambda c: c[1], reverse=True)


# ---------------------------------------------------------------------------
# ESPANSIONE DEL CONTESTO: dai chunk trovati ai pezzi di documento da leggere
# ---------------------------------------------------------------------------
# Il COLLEGAMENTO tra i chunk esiste gia' nel payload, senza bisogno di archi o
# grafi: ogni chunk ha "fonte" (il file) e "indice_chunk" (la posizione). I vicini
# del chunk #3 di un file sono i chunk #2 e #4 dello stesso file, e Qdrant li
# restituisce con un filtro su quei due campi, senza nessuna ricerca vettoriale.
#
# Quindi il reranker decide SE un documento e' pertinente e DOVE guardare;
# l'espansione decide QUANTO testo di quel documento far leggere all'LLM.

def _unisci_consecutivi(testi: list[str]) -> str:
    """
    Unisce chunk consecutivi dello stesso documento togliendo la sovrapposizione.

    ingest.py fa ripartire ogni chunk dagli ultimi blocchi interi del precedente:
    affiancandoli cosi' come sono, quei blocchi comparirebbero due volte.
    Cerco quindi la coda piu' lunga del testo accumulato che coincide con
    l'inizio del chunk successivo, e la salto.
    """
    blocchi = testi[0].split("\n\n")
    for testo in testi[1:]:
        nuovi = testo.split("\n\n")
        k = min(len(blocchi), len(nuovi) - 1)
        while k > 0 and blocchi[-k:] != nuovi[:k]:
            k -= 1
        blocchi.extend(nuovi[k:])
    return "\n\n".join(blocchi)


def _componi(testi_per_indice: dict[int, str]) -> str:
    """
    Da {indice: testo} al testo da mettere nel prompt: i chunk consecutivi
    vengono uniti, i salti segnalati con [...] (l'LLM deve sapere che li' manca
    un pezzo di documento, e non leggere due paragrafi lontani come contigui).
    """
    tratti, tratto, precedente = [], [], None
    for indice in sorted(testi_per_indice):
        if precedente is not None and indice != precedente + 1:
            tratti.append(_unisci_consecutivi(tratto))
            tratto = []
        tratto.append(testi_per_indice[indice])
        precedente = indice
    if tratto:
        tratti.append(_unisci_consecutivi(tratto))
    return "\n\n[...]\n\n".join(tratti)


def _leggi_chunk(client, fonte: str, indici: set[int]) -> dict[int, str]:
    """Legge da Qdrant i chunk indicati di un documento, per filtro sul payload."""
    punti, _ = client.scroll(
        collection_name=NOME_COLLECTION,
        scroll_filter=Filter(must=[
            FieldCondition(key="fonte", match=MatchValue(value=fonte)),
            FieldCondition(key="indice_chunk", match=MatchAny(any=sorted(indici))),
        ]),
        limit=len(indici),
        with_payload=True,
        with_vectors=False,      # servono i testi, non i vettori
    )
    return {p.payload["indice_chunk"]: p.payload["testo"] for p in punti}


def espandi_contesto(rilevanti: list, client) -> list[dict]:
    """
    Riceve i chunk che hanno superato soglia e reranking, e restituisce i PEZZI DI
    DOCUMENTO da passare all'LLM, uno per file, nell'ordine di rilevanza:

        {"fonte": ..., "testo": ..., "descrizione": "documento completo, 4 parti"}

    Per ogni documento:
      - corto (<= DOCUMENTO_INTERO_MAX_CHUNK chunk)  -> tutto il documento
      - lungo                                        -> chunk trovati + VICINI
      - se sfora BUDGET_CONTESTO                     -> solo i chunk trovati
      - se sfora ancora                              -> documento saltato

    NON cambia la decisione se rispondere: quella resta al reranker e alla soglia.
    Un documento entra nel prompt solo se almeno un suo chunk e' stato trovato.
    """
    # Raggruppo per documento, mantenendo l'ordine del reranker: il primo
    # documento e' quello col chunk migliore, e ha la precedenza sul budget.
    per_documento: dict[str, list] = {}
    for punto, _ in rilevanti:
        per_documento.setdefault(punto.payload["fonte"], []).append(punto)

    estratti, usati = [], 0
    for fonte, trovati in per_documento.items():
        testi_trovati = {p.payload["indice_chunk"]: p.payload["testo"] for p in trovati}
        # Assente negli indici creati prima di questa modifica: si ripiega sui vicini.
        totale = trovati[0].payload.get("totale_chunk")

        if totale is not None and totale <= DOCUMENTO_INTERO_MAX_CHUNK:
            voluti = set(range(totale))
        else:
            voluti = {
                vicino
                for indice in testi_trovati
                for vicino in range(indice - VICINI, indice + VICINI + 1)
                if vicino >= 0 and (totale is None or vicino < totale)
            }

        testi = _leggi_chunk(client, fonte, voluti) if voluti != set(testi_trovati) else testi_trovati
        testi.update(testi_trovati)   # i trovati ci sono di sicuro, anche se la lettura fallisse
        testo = _componi(testi)

        if usati + len(testo) > BUDGET_CONTESTO and len(testi) > len(testi_trovati):
            testi = testi_trovati     # ripiego: solo cio' che il reranker ha scelto
            testo = _componi(testi)
        if usati + len(testo) > BUDGET_CONTESTO and estratti:
            continue                  # non ci sta nemmeno cosi'; un documento piu' corto forse si'

        indici = sorted(testi)
        if totale is not None and len(indici) == totale:
            descrizione = f"documento completo, {totale} parti"
        else:
            parti = ", ".join(str(i + 1) for i in indici)
            descrizione = f"estratto: parti {parti}" + (f" di {totale}" if totale else "")

        estratti.append({"fonte": fonte, "testo": testo, "descrizione": descrizione})
        usati += len(testo)

    return estratti


def cerca(domanda: str) -> None:
    embedder = SentenceTransformer(percorso_modello(NOME_MODELLO_EMBEDDING))
    reranker = CrossEncoder(percorso_modello(NOME_MODELLO_RERANKER))
    client = QdrantClient(url=QDRANT_URL)

    riordinati, analisi = recupera_con_regole(domanda, embedder, reranker, client)
    print(descrivi_analisi(analisi))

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
