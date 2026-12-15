r"""
ISPEZIONE DI UN FILE GGUF
=========================
Apre un .gguf e ne stampa il contenuto senza caricarlo in memoria: metadati
(architettura, tokenizer, quantizzazione) e catalogo dei tensori.

Utile per:
  - sapere cosa hai scaricato prima di avviare un server da 2 minuti
  - verificare licenza e provenienza di un modello che rivendi al cliente
  - capire quanta memoria servira' (dimensione dei tensori, contesto massimo)

Il formato GGUF e' documentato qui:
https://github.com/ggml-org/ggml/blob/master/docs/gguf.md

Struttura del file:
  magic "GGUF" | versione | n_tensori | n_metadati | metadati... | tensori... | dati

Uso:  python ingestion/ispeziona_gguf.py                 (percorso di default)
      python ingestion/ispeziona_gguf.py C:\percorso\modello.gguf
      python ingestion/ispeziona_gguf.py modello.gguf --tensori
"""

import struct
import sys
from pathlib import Path

PERCORSO_DEFAULT = Path(r"C:\Users\mocha\dev\models\Qwen3-4B-Instruct-2507-Q4_K_M.gguf")

# Tipi dei valori nei metadati (enum del formato GGUF).
FORMATO = {0: ("<B", 1), 1: ("<b", 1), 2: ("<H", 2), 3: ("<h", 2),
           4: ("<I", 4), 5: ("<i", 4), 6: ("<f", 4), 7: ("<?", 1),
           10: ("<Q", 8), 11: ("<q", 8), 12: ("<d", 8)}

# Tipi di quantizzazione dei tensori (enum di GGML).
TIPO_TENSORE = {
    0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 6: "Q5_0", 7: "Q5_1",
    8: "Q8_0", 9: "Q8_1", 10: "Q2_K", 11: "Q3_K", 12: "Q4_K", 13: "Q5_K",
    14: "Q6_K", 15: "Q8_K", 16: "IQ2_XXS", 17: "IQ2_XS", 18: "IQ3_XXS",
    19: "IQ1_S", 20: "IQ4_NL", 21: "IQ3_S", 22: "IQ2_S", 23: "IQ4_XS",
    24: "I8", 25: "I16", 26: "I32", 27: "I64", 28: "F64", 29: "IQ1_M",
    30: "BF16",
}

# Metadati enormi (il vocabolario e le regole BPE): li conto senza tenerli.
VOLUMINOSI = ("tokenizer.ggml.tokens", "tokenizer.ggml.merges",
              "tokenizer.ggml.scores", "tokenizer.ggml.token_type")


def leggi(f):
    """Legge l'intestazione e restituisce (versione, n_tensori, metadati)."""
    if f.read(4) != b"GGUF":
        raise ValueError("Non e' un file GGUF (magic number mancante)")

    versione = struct.unpack("<I", f.read(4))[0]
    n_tensori = struct.unpack("<Q", f.read(8))[0]
    n_metadati = struct.unpack("<Q", f.read(8))[0]

    def stringa():
        n = struct.unpack("<Q", f.read(8))[0]
        return f.read(n).decode("utf-8", "replace")

    def valore(tipo, tieni=True):
        if tipo == 8:
            return stringa()
        if tipo == 9:                       # array
            tipo_el = struct.unpack("<I", f.read(4))[0]
            n = struct.unpack("<Q", f.read(8))[0]
            elementi = []
            for _ in range(n):
                v = valore(tipo_el)
                if tieni:
                    elementi.append(v)
            return elementi if tieni else f"<{n} elementi>"
        fmt, dim = FORMATO[tipo]
        return struct.unpack(fmt, f.read(dim))[0]

    metadati = {}
    for _ in range(n_metadati):
        chiave = stringa()
        tipo = struct.unpack("<I", f.read(4))[0]
        metadati[chiave] = valore(tipo, tieni=chiave not in VOLUMINOSI)

    # --- catalogo dei tensori (viene subito dopo i metadati)
    tensori = []
    for _ in range(n_tensori):
        nome = stringa()
        n_dim = struct.unpack("<I", f.read(4))[0]
        forma = [struct.unpack("<Q", f.read(8))[0] for _ in range(n_dim)]
        tipo = struct.unpack("<I", f.read(4))[0]
        struct.unpack("<Q", f.read(8))[0]          # offset, non ci serve
        tensori.append((nome, forma, TIPO_TENSORE.get(tipo, f"tipo{tipo}")))

    return versione, metadati, tensori


def main() -> None:
    argomenti = [a for a in sys.argv[1:] if not a.startswith("--")]
    mostra_tensori = "--tensori" in sys.argv
    percorso = Path(argomenti[0]) if argomenti else PERCORSO_DEFAULT

    if not percorso.exists():
        print(f"File non trovato: {percorso}")
        return

    with percorso.open("rb") as f:
        versione, meta, tensori = leggi(f)

    peso = percorso.stat().st_size
    print(f"\n{percorso.name}")
    print(f"{peso / 2**30:.2f} GB su disco | GGUF v{versione} | "
          f"{len(tensori)} tensori | {len(meta)} metadati")

    # --- identita' e licenza: la parte che conta se rivendi il modello
    print("\n" + "=" * 72)
    print("IDENTITA' E LICENZA")
    print("=" * 72)
    for k in ("general.name", "general.basename", "general.size_label",
              "general.license", "general.license.link", "general.quantized_by",
              "general.base_model.0.organization", "general.base_model.0.repo_url"):
        if k in meta:
            print(f"  {k.replace('general.', ''):32} {meta[k]}")

    # --- architettura: determina quanta memoria serve
    arch = meta.get("general.architecture", "?")
    print("\n" + "=" * 72)
    print(f"ARCHITETTURA ({arch})")
    print("=" * 72)
    for k, v in meta.items():
        if k.startswith(f"{arch}."):
            print(f"  {k[len(arch) + 1:]:32} {v}")

    # --- tokenizer
    print("\n" + "=" * 72)
    print("TOKENIZER")
    print("=" * 72)
    for k, v in meta.items():
        if k.startswith("tokenizer.") and k != "tokenizer.chat_template":
            testo = str(v)
            print(f"  {k[len('tokenizer.'):]:32} {testo[:60]}")
    if "tokenizer.chat_template" in meta:
        righe = meta["tokenizer.chat_template"].count("\n") + 1
        print(f"  {'chat_template':32} <template Jinja, {righe} righe>")

    # --- quantizzazione: quanti tensori per ciascun tipo
    print("\n" + "=" * 72)
    print("QUANTIZZAZIONE DEI TENSORI")
    print("=" * 72)
    conteggio, parametri = {}, {}
    for _, forma, tipo in tensori:
        n = 1
        for d in forma:
            n *= d
        conteggio[tipo] = conteggio.get(tipo, 0) + 1
        parametri[tipo] = parametri.get(tipo, 0) + n
    totale = sum(parametri.values())
    for tipo in sorted(conteggio, key=lambda t: -parametri[t]):
        quota = parametri[tipo] / totale * 100
        print(f"  {tipo:10} {conteggio[tipo]:4} tensori  "
              f"{parametri[tipo] / 1e9:6.3f} G parametri  ({quota:5.1f}%)  "
              f"{'#' * int(quota / 3)}")
    print(f"  {'TOTALE':10} {len(tensori):4} tensori  {totale / 1e9:6.3f} G parametri")
    print(f"\n  In F16 il file peserebbe ~{totale * 2 / 2**30:.1f} GB; "
          f"quantizzato ne pesa {peso / 2**30:.1f} GB "
          f"({peso / (totale * 2) * 100:.0f}% dell'originale).")

    # --- catalogo dei tensori (solo con --tensori: sono centinaia)
    if mostra_tensori:
        print("\n" + "=" * 72)
        print("CATALOGO DEI TENSORI")
        print("=" * 72)
        for nome, forma, tipo in tensori:
            print(f"  {nome:44} {str(forma):20} {tipo}")
    else:
        print("\n  (aggiungi --tensori per l'elenco completo dei tensori)")

    print()


if __name__ == "__main__":
    main()
