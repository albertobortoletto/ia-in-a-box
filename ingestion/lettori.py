"""
LETTORI: da file a testo
========================
Un lettore per ogni formato. Tutti restituiscono TESTO, con i blocchi logici
(un paragrafo, una riga di tabella, una slide) separati da riga vuota "\\n\\n":
e' il confine che il chunker di ingest.py rispetta quando spezza.

Formati supportati:
    .txt .md        testo semplice
    .pdf            PDF con testo selezionabile (le scansioni richiedono OCR)
    .docx           Word: paragrafi, titoli e tabelle, nell'ordine del documento
    .pptx           PowerPoint: una sezione per slide, piu' le note del relatore
    .xlsx .xlsm     Excel: ogni riga diventa un blocco autosufficiente
    .csv            come Excel

Il punto delicato sono le TABELLE (Excel, CSV, tabelle di Word e PowerPoint).
Una tabella trasformata in testo "normale" perde le intestazioni:

    Rossi Srl | Padova | 45000 | 2025          <- 45000 cosa? fatturato? crediti?

Quando il chunker la spezza, un pezzo contiene solo numeri senza significato.
Qui invece ogni riga porta con se' le intestazioni:

    [Clienti, riga 3] Cliente: Rossi Srl | Citta': Padova | Fatturato 2025: 45000

Cosi' qualunque pezzo finisca in un chunk resta comprensibile da solo, sia per
il modello di embedding sia per l'LLM.
"""

import csv
import datetime as dt
from pathlib import Path

import fitz  # PyMuPDF
import openpyxl
from docx import Document as DocumentoWord
from docx.table import Table as TabellaWord
from docx.text.paragraph import Paragraph as ParagrafoWord
from pptx import Presentation

FORMATI_SUPPORTATI = {".txt", ".md", ".pdf", ".docx", ".pptx", ".xlsx", ".xlsm", ".csv"}

# Formati riconosciuti ma non leggibili: meglio dirlo che ignorarli in silenzio.
# Sono i vecchi formati binari di Office (precedenti al 2007).
FORMATI_OBSOLETI = {
    ".doc": "Word 97-2003: aprilo e salvalo come .docx",
    ".xls": "Excel 97-2003: aprilo e salvalo come .xlsx",
    ".ppt": "PowerPoint 97-2003: aprilo e salvalo come .pptx",
}


# ---------------------------------------------------------------------------
# UTILITA' COMUNI
# ---------------------------------------------------------------------------

def _valore(v) -> str:
    """Rende leggibile il contenuto di una cella."""
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.strftime("%d/%m/%Y") if v.time() == dt.time(0) else v.strftime("%d/%m/%Y %H:%M")
    if isinstance(v, dt.date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _righe_come_blocchi(righe: list[list[str]], etichetta: str) -> list[str]:
    """
    Trasforma una tabella in blocchi di testo autosufficienti.

    La prima riga non vuota fa da intestazione. Ogni riga successiva diventa
        [etichetta, riga N] Intestazione1: valore1 | Intestazione2: valore2
    Le celle vuote vengono saltate: "Note: " senza valore e' solo rumore.
    """
    righe = [r for r in righe if any(c for c in r)]
    if not righe:
        return []

    intestazioni = [c or f"colonna {i + 1}" for i, c in enumerate(righe[0])]
    blocchi = []
    for numero, riga in enumerate(righe[1:], start=2):
        coppie = [f"{intestazioni[i] if i < len(intestazioni) else f'colonna {i + 1}'}: {c}"
                  for i, c in enumerate(riga) if c]
        if coppie:
            blocchi.append(f"[{etichetta}, riga {numero}] " + " | ".join(coppie))

    # Tabella con la sola intestazione: la tengo come contenuto.
    if not blocchi:
        blocchi.append(f"[{etichetta}] " + " | ".join(c for c in righe[0] if c))
    return blocchi


# ---------------------------------------------------------------------------
# UN LETTORE PER FORMATO
# ---------------------------------------------------------------------------

def leggi_testo(percorso: Path) -> str:
    try:
        # utf-8-sig: come utf-8, ma se il file inizia col BOM (il marcatore
        # invisibile che Excel aggiunge esportando "CSV UTF-8") lo toglie.
        # Altrimenti finirebbe attaccato al nome della prima colonna.
        return percorso.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        # File salvati da programmi Windows datati: codifica occidentale.
        return percorso.read_text(encoding="cp1252")


def leggi_pdf(percorso: Path) -> str:
    """
    Solo PDF con testo selezionabile. Su una scansione restituisce una stringa
    vuota, e ingest.py lo segnala: li' servira' l'OCR.
    Le pagine vengono separate da riga vuota, cosi' fanno da confine per il chunker.
    """
    with fitz.open(percorso) as documento:
        pagine = [pagina.get_text().strip() for pagina in documento]
    return "\n\n".join(p for p in pagine if p)


def leggi_word(percorso: Path) -> str:
    """
    Paragrafi e tabelle NELL'ORDINE in cui compaiono.

    python-docx espone paragrafi e tabelle come due liste separate
    (doc.paragraphs e doc.tables): usandole cosi' una tabella finirebbe staccata
    dal paragrafo che la introduce. Percorro invece gli elementi del corpo del
    documento uno dopo l'altro.
    """
    documento = DocumentoWord(percorso)
    blocchi = []
    n_tabella = 0

    for elemento in documento.element.body.iterchildren():
        tag = elemento.tag.rsplit("}", 1)[-1]   # "{namespace}p" -> "p"

        if tag == "p":
            paragrafo = ParagrafoWord(elemento, documento)
            testo = paragrafo.text.strip()
            if not testo:
                continue
            stile = (paragrafo.style.name or "").lower() if paragrafo.style else ""
            # Titoli marcati: aiutano l'LLM a capire la struttura del documento.
            if stile.startswith(("heading", "titolo", "title")):
                testo = f"## {testo}"
            blocchi.append(testo)

        elif tag == "tbl":
            n_tabella += 1
            tabella = TabellaWord(elemento, documento)
            righe = [[c.text.strip() for c in riga.cells] for riga in tabella.rows]
            blocchi.extend(_righe_come_blocchi(righe, f"tabella {n_tabella}"))

    return "\n\n".join(blocchi)


def leggi_powerpoint(percorso: Path) -> str:
    """Un blocco per slide: titolo, testi, tabelle e note del relatore."""
    presentazione = Presentation(percorso)
    blocchi = []

    def testi_forma(forma, raccolti: list[str], tabelle: list[list[list[str]]]):
        # I gruppi contengono altre forme: vanno visitati ricorsivamente.
        if forma.shape_type == 6 and hasattr(forma, "shapes"):   # 6 = GROUP
            for interna in forma.shapes:
                testi_forma(interna, raccolti, tabelle)
            return
        if getattr(forma, "has_table", False) and forma.has_table:
            tabelle.append([[c.text.strip() for c in riga.cells] for riga in forma.table.rows])
            return
        if getattr(forma, "has_text_frame", False) and forma.has_text_frame:
            testo = forma.text_frame.text.strip()
            if testo:
                raccolti.append(testo)

    for numero, slide in enumerate(presentazione.slides, start=1):
        titolo = slide.shapes.title.text.strip() if slide.shapes.title is not None else ""
        testi, tabelle = [], []
        for forma in slide.shapes:
            if slide.shapes.title is not None and forma.shape_id == slide.shapes.title.shape_id:
                continue
            testi_forma(forma, testi, tabelle)

        intestazione = f"## Slide {numero}" + (f": {titolo}" if titolo else "")
        contenuto = [intestazione] + testi

        if slide.has_notes_slide:
            note = slide.notes_slide.notes_text_frame.text.strip()
            if note:
                contenuto.append(f"Note del relatore: {note}")

        blocchi.append("\n".join(contenuto))
        for i, tabella in enumerate(tabelle, start=1):
            blocchi.extend(_righe_come_blocchi(tabella, f"slide {numero}, tabella {i}"))

    return "\n\n".join(blocchi)


def leggi_excel(percorso: Path) -> str:
    """
    Tutti i fogli, una riga = un blocco con le intestazioni ripetute.

    data_only=True legge i VALORI calcolati, non le formule ("=B2*1.22").
    Attenzione: Excel salva nel file l'ultimo valore calcolato; un file generato
    da un programma che non ricalcola (non da Excel) puo' avere celle vuote dove
    c'e' una formula.
    """
    cartella = openpyxl.load_workbook(percorso, read_only=True, data_only=True)
    blocchi = []
    try:
        for foglio in cartella.worksheets:
            righe = [[_valore(v) for v in riga] for riga in foglio.iter_rows(values_only=True)]
            blocchi.extend(_righe_come_blocchi(righe, f"foglio {foglio.title}"))
    finally:
        cartella.close()
    return "\n\n".join(blocchi)


def leggi_csv(percorso: Path) -> str:
    """
    Come Excel. Il separatore viene riconosciuto da solo: gli Excel italiani
    esportano con ";" (la virgola e' il separatore decimale), quelli inglesi con ",".
    """
    testo = leggi_testo(percorso)
    try:
        dialetto = csv.Sniffer().sniff(testo[:5000], delimiters=";,\t|")
    except csv.Error:
        dialetto = csv.excel
    righe = [[c.strip() for c in r] for r in csv.reader(testo.splitlines(), dialetto)]
    return "\n\n".join(_righe_come_blocchi(righe, percorso.stem))


LETTORI = {
    ".txt": leggi_testo,
    ".md": leggi_testo,
    ".pdf": leggi_pdf,
    ".docx": leggi_word,
    ".pptx": leggi_powerpoint,
    ".xlsx": leggi_excel,
    ".xlsm": leggi_excel,
    ".csv": leggi_csv,
}


def leggi_documento(percorso: Path) -> str:
    """Punto di ingresso unico: sceglie il lettore in base all'estensione."""
    estensione = percorso.suffix.lower()
    if estensione in FORMATI_OBSOLETI:
        raise ValueError(FORMATI_OBSOLETI[estensione])
    if estensione not in LETTORI:
        raise ValueError(f"formato non supportato: {estensione}")
    return LETTORI[estensione](percorso)
