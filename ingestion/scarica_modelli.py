"""
DOWNLOAD DEI MODELLI - l'unico script che usa internet
======================================================
Va eseguito UNA volta, durante l'installazione, con la macchina connessa.
Scarica i tre modelli indicati nel .env nella cartella CARTELLA_MODELLI:

    <CARTELLA_MODELLI>/
        intfloat--multilingual-e5-small/     embedding (bi-encoder)
        BAAI--bge-reranker-v2-m3/            reranker (cross-encoder)
        Qwen3-4B-Instruct-2507-Q4_K_M.gguf   LLM

Dopo, la macchina puo' essere scollegata: tutti gli altri script caricano i
modelli da quelle cartelle e non contattano nessuno.

Se un modello e' gia' presente viene saltato, quindi rilanciarlo e' innocuo.
Per aggiungere un modello nuovo: cambia il nome nel .env e rilancia.

Uso:  python ingestion/scarica_modelli.py
"""

import os
import shutil
import sys
from pathlib import Path

# Deve venire PRIMA di qualsiasi import di huggingface_hub (anche indiretto):
# modelli.py imposta la modalita' offline con setdefault, e questi valori
# espliciti la sovrascrivono solo per questo processo.
os.environ["HF_HUB_OFFLINE"] = "0"
os.environ["TRANSFORMERS_OFFLINE"] = "0"

sys.path.insert(0, str(Path(__file__).parent))
from modelli import CARTELLA_MODELLI, cartella_locale  # noqa: E402
from search import NOME_MODELLO_EMBEDDING, NOME_MODELLO_RERANKER  # noqa: E402

from huggingface_hub import HfApi, hf_hub_download, snapshot_download  # noqa: E402

REPO_GGUF = os.getenv("REPO_GGUF", "unsloth/Qwen3-4B-Instruct-2507-GGUF")
FILE_GGUF = os.getenv("MODELLO_GGUF", "Qwen3-4B-Instruct-2507-Q4_K_M.gguf")

# Molti repository contengono lo stesso modello in piu' formati (ONNX, OpenVINO,
# TensorFlow, Flax...). A noi serve solo quello PyTorch: gli altri sono spazio
# sprecato, a volte gigabyte.
FORMATI_INUTILI = ["*.onnx", "onnx/*", "openvino/*", "*.msgpack", "*.h5",
                   "*.ot", "*.tflite", "coreml/*"]


def dimensione(percorso: Path) -> str:
    if percorso.is_file():
        byte = percorso.stat().st_size
    else:
        byte = sum(f.stat().st_size for f in percorso.rglob("*") if f.is_file())
    return f"{byte / 2**30:.2f} GB" if byte > 2**30 else f"{byte / 2**20:.0f} MB"


def scarica_da_huggingface(nome: str) -> None:
    destinazione = cartella_locale(nome)
    if (destinazione / "config.json").exists():
        print(f"[=] {nome}: gia' presente ({dimensione(destinazione)})")
        return

    print(f"[.] {nome}: scarico...")

    # Se il repository ha i pesi in .safetensors, la versione .bin e' un
    # doppione: non serve scaricarla.
    file_repo = HfApi().list_repo_files(nome)
    da_scartare = list(FORMATI_INUTILI)
    if any(f.endswith(".safetensors") for f in file_repo):
        da_scartare.append("pytorch_model*.bin")

    # Passo 1: scarica nella cache di HuggingFace. Se i file ci sono gia'
    # (ad esempio da usi precedenti), non vengono riscaricati.
    cache = snapshot_download(nome, ignore_patterns=da_scartare)

    # Passo 2: copia nella nostra cartella. copytree segue i symlink della cache
    # e copia i file veri, quindi la cartella risultante e' autosufficiente e si
    # puo' spostare o copiare su un'altra macchina.
    shutil.copytree(cache, destinazione, dirs_exist_ok=True)
    print(f"[+] {nome}: pronto in {destinazione} ({dimensione(destinazione)})")


def scarica_gguf() -> None:
    destinazione = CARTELLA_MODELLI / FILE_GGUF
    if destinazione.exists():
        print(f"[=] {FILE_GGUF}: gia' presente ({dimensione(destinazione)})")
        return

    print(f"[.] {FILE_GGUF}: scarico da {REPO_GGUF} (puo' richiedere molti minuti)...")
    hf_hub_download(REPO_GGUF, FILE_GGUF, local_dir=CARTELLA_MODELLI)
    print(f"[+] {FILE_GGUF}: pronto ({dimensione(destinazione)})")


def main() -> None:
    CARTELLA_MODELLI.mkdir(parents=True, exist_ok=True)
    print(f"Cartella dei modelli: {CARTELLA_MODELLI}\n")

    scarica_da_huggingface(NOME_MODELLO_EMBEDDING)
    scarica_da_huggingface(NOME_MODELLO_RERANKER)
    scarica_gguf()

    print("\n[OK] Tutti i modelli sono in locale.")
    print("     Da qui in poi nessuno script ha bisogno di internet.")


if __name__ == "__main__":
    main()
