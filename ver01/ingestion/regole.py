"""
REGOLE DI RICERCA: FILTRI E AUTOREVOLEZZA
=========================================
La ricerca vettoriale sa una sola cosa: quanto un testo SOMIGLIA alla domanda.
Su un archivio vero non basta, per due motivi diversi.

1. FILTRI - "dove cercare"
   300 clienti con lo stesso contratto tipo producono 900 chunk quasi identici:
   il contratto del cliente giusto annega tra i gemelli (misurato: posizione 140
   su 10.000 chunk). Se la domanda NOMINA il cliente, si cerca solo nelle sue
   cartelle. Misurato: 11 domande perse su 11 recuperate, in posizione 1-3.

2. AUTOREVOLEZZA - "a chi credere"
   "Quanto costa il QE-220?" trova offerte e listini vecchi, tutti PERTINENTI
   (il reranker da' 0,98 a un'offerta del 2024: parla davvero di quel prezzo).
   Ma solo il listino in vigore FA FEDE. Il reranker misura la pertinenza,
   non l'autorevolezza: quella e' una regola dell'azienda, e va scritta qui.

LE REGOLE, in ordine di applicazione
------------------------------------
R1  CIO' CHE L'UTENTE DICE VINCE       un cliente o un anno nominati nella domanda
                                       diventano filtri, e prevalgono su tutto il resto.
R2  OGNI INFORMAZIONE HA LA SUA FONTE  un prezzo si cerca nei listini, una penale nei
                                       contratti, un DPI nelle procedure (REGOLE_FONTE).
R3  VINCE LA VERSIONE IN VIGORE        tra piu' anni dello stesso tipo di documento,
                                       se la domanda non dice l'anno, resta il piu' recente.
R4  MAI PEGGIO DI PRIMA                se la ricerca filtrata non trova nulla sopra
                                       soglia, si allarga: prima senza tipo, poi senza
                                       filtri. Un filtro sbagliato non deve far perdere
                                       una risposta che la ricerca libera avrebbe trovato.
R5  SI DICE COSA SI E' FATTO           l'analisi restituisce filtri, regole e livello
                                       di ripiego: chi risponde puo' mostrarli.

Tutto cio' che e' qui dentro NON richiede un LLM: sono confronti di testo con un
vocabolario, quindi costano zero, sono ripetibili e si possono spiegare al cliente.

Il vocabolario (clienti, anni, tipi di documento) non e' scritto a mano: si legge
dai nomi delle cartelle gia' indicizzate. Le REGOLE_FONTE invece si concordano
col cliente in installazione: dipendono da come si chiamano le SUE cartelle.
"""

import re
import time
import unicodedata

from qdrant_client.models import FieldCondition, Filter, MatchAny

# ---------------------------------------------------------------------------
# CONFIGURAZIONE (da adattare a ogni cliente)
# ---------------------------------------------------------------------------

# R2: quale tipo di documento fa fede per quale informazione.
#   parole    : se una di queste compare nella domanda, la regola scatta
#   tipo      : nome della CARTELLA che contiene quel tipo di documento
#   non_se_entita : la regola non scatta se la domanda nomina un cliente.
#               "Quanto costa il QE-220?" -> listino.
#               "Quanto abbiamo fatto pagare il QE-220 a Bianchi?" -> li' la
#               risposta giusta e' proprio l'offerta, non il listino.
REGOLE_FONTE = [
    {"nome": "prezzi dal listino",
     "parole": ["costa", "costano", "prezzo", "prezzi", "listino", "quanto viene"],
     "tipo": "Listini", "non_se_entita": True},
    {"nome": "condizioni dal contratto",
     "parole": ["penale", "penali", "canone", "tempi di intervento", "entro quante ore",
                "durata del contratto", "disdetta", "rinnovo", "contratto", "contratti",
                "allegato", "impianti coperti", "coperti dal contratto"],
     "tipo": "Contratti"},
    {"nome": "sicurezza dalle procedure",
     "parole": ["dpi", "dispositivi di protezione", "sicurezza", "procedura", "procedure"],
     "tipo": "Procedure"},
    {"nome": "offerte",
     "parole": ["offerta", "offerte", "preventivo", "preventivi"],
     "tipo": "Offerte"},
    {"nome": "verbali",
     "parole": ["verbale", "verbali", "riunione", "deciso", "decisione"],
     "tipo": "Verbali"},
    {"nome": "rapporti di intervento",
     "parole": ["rapporto di intervento", "rapporti di intervento", "ore lavorate",
                "intervento eseguito", "interventi eseguiti"],
     "tipo": "Interventi"},
    {"nome": "corrispondenza",
     "parole": ["email", "e mail", "mail", "corrispondenza", "scritto", "sollecito"],
     "tipo": "Corrispondenza"},
]

# Cartelle che raggruppano ma non identificano nulla: non sono "entita'".
# (Le cartelle dai nomi generici come "Documenti Condivisi" sono in search.py.)
CATEGORIE = {"clienti", "fornitori", "commesse", "progetti", "archivio", "scansioni"}

# Forme societarie: "Lombardo Elettrotecnica" deve trovare sia la Srl che la Snc.
FORME_SOCIETARIE = {"srl", "s r l", "spa", "s p a", "snc", "s n c", "sas", "s a s",
                    "sapa", "ss", "srls"}

ANNO = re.compile(r"\b(19[89]\d|20\d\d)\b")

# Il vocabolario si rilegge da Qdrant al massimo ogni 10 minuti (il backend resta
# acceso per giorni, e intanto l'archivio cambia).
DURATA_VOCABOLARIO = 600


# ---------------------------------------------------------------------------
# NORMALIZZAZIONE: confrontare testi scritti in modi diversi
# ---------------------------------------------------------------------------

def normalizza(testo: str) -> str:
    """Minuscolo, senza accenti e punteggiatura, spazi singoli.
    "Bianchi Costruzioni S.r.l." e "bianchi costruzioni srl" diventano uguali."""
    testo = unicodedata.normalize("NFKD", testo)
    testo = "".join(c for c in testo if not unicodedata.combining(c))
    testo = re.sub(r"[^\w\s]", " ", testo.lower())
    return re.sub(r"\s+", " ", testo).strip()


def nucleo(nome: str) -> str:
    """Il nome senza forma societaria: "lombardo elettrotecnica srl" -> "lombardo elettrotecnica"."""
    n = normalizza(nome)
    for forma in sorted(FORME_SOCIETARIE, key=len, reverse=True):
        if n.endswith(" " + forma):
            return n[: -len(forma) - 1].strip()
    return n


def contiene(testo_normalizzato: str, frase: str) -> bool:
    """La frase compare come parole intere (non "costa" dentro "costante")."""
    return re.search(rf"\b{re.escape(normalizza(frase))}\b", testo_normalizzato) is not None


# ---------------------------------------------------------------------------
# VOCABOLARIO: cosa c'e' nell'archivio
# ---------------------------------------------------------------------------

_cache: dict = {}


def vocabolario(client, collection: str, cartelle_generiche: set[str]) -> dict:
    """
    Legge da Qdrant tutti i nomi di cartella (campo "cartelle", gia' indicizzato)
    e li divide in anni, tipi di documento ed entita' (clienti, commesse...).
    """
    in_cache = _cache.get(collection)
    if in_cache and time.time() - in_cache["letto_il"] < DURATA_VOCABOLARIO:
        return in_cache

    try:
        valori = [h.value for h in client.facet(collection, key="cartelle", limit=100_000).hits]
    except Exception:
        valori = []     # collection senza sottocartelle o senza indice: nessun filtro

    tipi_configurati = {r["tipo"] for r in REGOLE_FONTE}
    anni, tipi, entita = set(), set(), {}
    for v in valori:
        n = normalizza(v)
        if ANNO.fullmatch(v.strip()):
            anni.add(v.strip())
        elif v in tipi_configurati:
            tipi.add(v)
        elif n in cartelle_generiche or n in CATEGORIE or len(n) < 4:
            continue
        else:
            entita[v] = nucleo(v)

    risultato = {"anni": anni, "tipi": tipi, "entita": entita, "letto_il": time.time()}
    _cache[collection] = risultato
    return risultato


# ---------------------------------------------------------------------------
# ANALISI DELLA DOMANDA
# ---------------------------------------------------------------------------

def analizza(domanda: str, voc: dict) -> dict:
    """
    Cosa dice la domanda, in termini di filtri e regole. Nessun LLM.

        "Entro quante ore interviene il fornitore per Lombardo Elettrotecnica?"
        -> entita: [Lombardo Elettrotecnica Srl, Lombardo Elettrotecnica Snc]
           tipi:   [Contratti]            (regola "condizioni dal contratto")
    """
    testo = normalizza(domanda)

    # R1a - entita' nominate. Prima il nome completo; se non c'e', il nucleo
    # senza forma societaria (che puo' corrispondere a PIU' aziende: le prendo
    # tutte e lo segnalo, invece di sceglierne una a caso).
    complete = [e for e in voc["entita"] if contiene(testo, e)]
    if complete:
        # "Longo Edilizia Srl" contiene anche il nucleo di "Longo Edilizia SpA":
        # se un nome completo c'e', gli altri omonimi non contano.
        entita = complete
    else:
        entita = [e for e, n in voc["entita"].items() if len(n) >= 4 and contiene(testo, n)]

    # R1b - anni nominati (anche dentro codici come CM-2026-0033).
    anni = sorted({a for a in ANNO.findall(domanda) if a in voc["anni"]})

    # R2 - quale tipo di documento fa fede per cio' che si chiede.
    tipi, regole = [], []
    for r in REGOLE_FONTE:
        if r["tipo"] not in voc["tipi"]:
            continue                  # questo archivio non ha quel tipo di cartella
        if r.get("non_se_entita") and entita:
            continue
        if any(contiene(testo, p) for p in r["parole"]):
            tipi.append(r["tipo"])
            regole.append(r["nome"])

    return {"entita": entita, "anni": anni, "tipi": sorted(set(tipi)),
            "regole": regole, "ambigua": len(entita) > 1 and not complete}


def filtro(analisi: dict, con_tipo: bool = True) -> Filter | None:
    """Traduce l'analisi in un filtro Qdrant. Ogni condizione deve valere (AND);
    dentro una condizione basta uno dei valori (OR): "Srl oppure Snc"."""
    condizioni = []
    if analisi["entita"]:
        condizioni.append(FieldCondition(key="cartelle", match=MatchAny(any=analisi["entita"])))
    if analisi["anni"]:
        condizioni.append(FieldCondition(key="cartelle", match=MatchAny(any=analisi["anni"])))
    if con_tipo and analisi["tipi"]:
        condizioni.append(FieldCondition(key="cartelle", match=MatchAny(any=analisi["tipi"])))
    return Filter(must=condizioni) if condizioni else None


# ---------------------------------------------------------------------------
# R3 - VERSIONE IN VIGORE
# ---------------------------------------------------------------------------

def _anno_documento(payload: dict) -> int | None:
    for c in payload.get("cartelle") or []:
        if ANNO.fullmatch(c):
            return int(c)
    trovati = ANNO.findall(payload.get("fonte", "").rsplit("/", 1)[-1])
    return int(trovati[-1]) if trovati else None


def _famiglia(payload: dict, voc: dict) -> tuple:
    """Documenti "dello stesso tipo e della stessa entita'": le versioni di anni
    diversi di una stessa cosa (i listini 2024-2025-2026; i contratti annuali
    di un cliente)."""
    cartelle = payload.get("cartelle") or []
    tipo = next((c for c in cartelle if c in voc["tipi"]), None)
    entita = tuple(c for c in cartelle if c in voc["entita"])
    return (tipo, entita)


def solo_versioni_in_vigore(riordinati: list, analisi: dict, voc: dict) -> tuple[list, int]:
    """
    Se la domanda non dice l'anno, tra i documenti della stessa famiglia tiene
    solo quelli dell'anno piu' recente. Restituisce (lista filtrata, n. scartati).

    Non tocca i documenti senza tipo riconosciuto o senza anno: nel dubbio non
    si scarta nulla.
    """
    if analisi["anni"]:
        return riordinati, 0          # R1: l'utente ha chiesto un anno preciso

    piu_recente: dict = {}
    for punto, _ in riordinati:
        fam, anno = _famiglia(punto.payload, voc), _anno_documento(punto.payload)
        if fam[0] and anno:
            piu_recente[fam] = max(anno, piu_recente.get(fam, anno))

    tenuti = []
    for punto, punteggio in riordinati:
        fam, anno = _famiglia(punto.payload, voc), _anno_documento(punto.payload)
        if fam[0] and anno and anno < piu_recente[fam]:
            continue
        tenuti.append((punto, punteggio))
    return tenuti, len(riordinati) - len(tenuti)
