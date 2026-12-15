# ia-in-a-box

**English** · [Italiano](README.it.md)

A fully local document assistant for small companies. Employees ask questions in
plain language and get an answer **grounded only in the company's own
documents**, with a citation to the source. Everything runs on one machine in
the office: no document, question or answer ever leaves the local network.

The project comes in two versions:

| | What it is | Status |
|---|---|---|
| [`ver01/`](ver01/) | A RAG pipeline written from scratch in Python (~2,700 lines): FastAPI, Qdrant, llama.cpp, sentence-transformers | Working prototype and test bench |
| [`ver02/`](ver02/) | [AnythingLLM](https://github.com/Mintplex-Labs/anything-llm) 1.16.1 with 19 declared patches and 17 new files, packaged as a Mac mini appliance | Target product |

ver01 proved which retrieval choices matter on Italian business documents.
ver02 carries those choices into AnythingLLM, so users, permissions, chat
history and document management don't have to be written from scratch.

---

## Why

Off-the-shelf assistants fail a small company in three ways:

1. **They send data out.** Cloud chatbots are not an option for contracts,
   price lists and customer records.
2. **They make things up.** Asked about something that is not in the archive,
   an LLM answers anyway, plausibly and wrongly.
3. **They don't know where documents live.** Company files sit on a network
   share, in a folder tree that changes every day, not in an upload box.

ia-in-a-box answers each of these: it runs offline, **says "I don't know"**
when retrieval finds nothing relevant enough, and indexes the network folder
directly, folder path included.

---

## How retrieval works

```
question
   │
   ├─ stage 1  bi-encoder      multilingual-e5-small     → 20 candidates  (fast, coarse)
   ├─ stage 2  cross-encoder   multilingual reranker     → top 5          (slow, precise)
   ├─ threshold on the RERANK score  → below it: "not found", the LLM is never called
   ├─ context expansion        neighbouring chunks, or the whole document if short
   ├─ prompt                   folder path + chunks + question, citation required
   └─ local LLM                temperature 0, answers only from the documents
```

The choices that made the difference on Italian documents:

- **Multilingual models.** English-only embedding and reranking models produce
  near-random rankings on Italian text. Both stages use multilingual models.
- **The threshold applies to the cross-encoder score.** On the test archive the
  right chunk scores around 0.84 against under 0.01 for the rest: a gap wide
  enough to abstain instead of answering from the wrong document.
- **The folder path is context.** `Clienti/Bianchi Costruzioni/2026/offerta.pdf`
  says who and when before the text does. Every chunk carries its path.
- **Neighbouring chunks.** A price-list entry is in one chunk and "prices
  exclude VAT" is in the next. Expanding the context avoids correct but
  incomplete answers.
- **Idempotent indexing.** Point ids are deterministic (UUIDv5), so
  re-indexing overwrites instead of duplicating.

---

## ver01 and ver02 compared

✅ present · ⚠️ present but inadequate · ❌ missing

| | ver01 | AnythingLLM 1.16.1 | ver02 |
|---|:---:|:---:|:---:|
| Multilingual embedding | ✅ | ⚠️ English default | ✅ |
| Multilingual cross-encoder reranking | ✅ | ⚠️ English-only default | ✅ |
| Anti-hallucination threshold on the rerank score | ✅ | ❌ applied to cosine similarity | ✅ |
| Folder path as context | ✅ | ❌ file name only | ✅ |
| Neighbour / whole-document expansion | ✅ | ❌ | ✅ |
| Recursive network-folder sync, incremental, removes deleted files | ✅ | ❌ manual upload | ✅ |
| No outbound calls (telemetry, pricing list, hub, model downloads) | ✅ | ❌ | ✅ enforced and verified |
| OCR for scanned PDFs | ❌ | ✅ | ✅ |
| Users, roles, permissions | ❌ | ✅ | ✅ |
| Chat history and threads | ❌ | ✅ | ✅ |
| Per-department workspaces | ❌ | ✅ | ✅ |
| API with Swagger, embeddable widget | ⚠️ 2 routes | ✅ | ✅ |
| Click-through to the original file | ✅ | ❌ | ❌ to do |

The four AnythingLLM defects that ver02 fixes, with file references, are in
[`ver02/LEGGIMI.md`](ver02/LEGGIMI.md) and [`ver02/patch/patches.js`](ver02/patch/patches.js).

---

## Repository layout

```
ia-in-a-box/
├── ver01/                     from-scratch RAG (Python)
│   ├── ingestion/             readers, chunking, indexing, retrieval, RAG
│   ├── backend/               FastAPI server + single-page chat
│   ├── valutazione/           evaluation set and scoring script
│   ├── data/documenti_test/   synthetic sample documents (invented data)
│   └── docker-compose.yml     Qdrant + llama.cpp server
└── ver02/                     AnythingLLM-based appliance
    ├── patch/                 the 19 patches and the script that applies them
    ├── overlay/               the 17 new files (no AnythingLLM file duplicated)
    ├── scripts/               install and operations (bash, macOS)
    ├── config/                example .env and launchd units
    └── docs/                  install, architecture, operations, retrieval tuning
```

Documentation inside each version is in Italian.

---

## Quick start

### ver01 (Windows, Linux or macOS)

Requires Python 3.11+ and Docker.

```bash
cd ver01
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt     # on Linux/macOS: .venv/bin/python
echo "CARTELLA_MODELLI=/path/to/models" > .env              # hardware presets in .env.esempi
.venv/Scripts/python ingestion/scarica_modelli.py           # the ONLY step that needs internet
docker compose up -d                                        # Qdrant + local LLM
.venv/Scripts/python ingestion/ingest.py                    # index data/documenti_test
.venv/Scripts/python backend/main.py                        # http://localhost:8000
```

Diagnose a single query, with the scores of both stages:

```bash
.venv/Scripts/python ingestion/search.py "quanto costa il quadro elettrico industriale?"
```

Full guide: [`ver01/README.md`](ver01/README.md).

### ver02 (macOS, Mac mini)

Requires the AnythingLLM 1.16.1 sources, Node.js and a native
[Ollama](https://ollama.com) install (not in Docker: Docker on macOS has no GPU
access).

```bash
cd ver02
./scripts/00_prepara.sh /path/to/anything-llm   # builds app/ = upstream + patches + overlay
./scripts/01_installa.sh                        # dependencies and build
./scripts/03_configura.sh                       # secrets, workspace, branding
./scripts/02_scarica_modelli.sh                 # the ONLY step that needs internet
./scripts/avvia.sh
./scripts/sincronizza.sh                        # index the company folder
./scripts/verifica_offline.sh                   # prove nothing talks to the outside
```

Then open `http://localhost:3001`, create the admin and **enable multi-user
mode before exposing the machine on the office network**.

Full guide: [`ver02/docs/INSTALLAZIONE_MAC_MINI.md`](ver02/docs/INSTALLAZIONE_MAC_MINI.md).

---

## Roadmap

- [ ] ver02: link from a citation to the original file (ported from ver01)
- [ ] Benchmarks on real Mac mini hardware: tokens/s, first-index time, memory with concurrent users
- [ ] Section-aware chunking (Word headings, pages) instead of fixed size
- [ ] Aggregate questions ("all customers in 2025") through structured extraction

---

## License

This project is released under the [MIT License](LICENSE).

ver02 modifies [AnythingLLM](https://github.com/Mintplex-Labs/anything-llm) by
Mintplex Labs, which is also MIT licensed. Its sources are not included in this
repository: `ver02/scripts/00_prepara.sh` takes them as input and the upstream
license stays in `app/LICENSE`. Embedding, reranking and language models are
downloaded separately and are subject to their own licenses.
