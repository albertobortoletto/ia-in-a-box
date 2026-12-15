# ia-in-a-box

[English](README.md) · **Italiano**

Un assistente documentale interamente locale per piccole aziende. I dipendenti
fanno una domanda a parole loro e ottengono una risposta **basata solo sui
documenti dell'azienda**, con la citazione della fonte. Tutto gira su una sola
macchina in ufficio: nessun documento, domanda o risposta esce dalla rete
aziendale.

Il progetto ha due versioni:

| | Cos'è | Stato |
|---|---|---|
| [`ver01/`](ver01/) | Una pipeline RAG scritta da zero in Python (~2.700 righe): FastAPI, Qdrant, llama.cpp, sentence-transformers | Prototipo funzionante e banco di prova |
| [`ver02/`](ver02/) | [AnythingLLM](https://github.com/Mintplex-Labs/anything-llm) 1.16.1 con 19 modifiche dichiarate e 17 file nuovi, confezionato come appliance su Mac mini | Prodotto di riferimento |

ver01 ha dimostrato quali scelte di retrieval contano sui documenti aziendali
in italiano. ver02 porta quelle scelte dentro AnythingLLM, così utenti,
permessi, cronologia e gestione documenti non vanno riscritti da zero.

---

## Perché

Gli assistenti pronti all'uso deludono una piccola azienda in tre modi:

1. **Mandano i dati fuori.** Un chatbot in cloud non è un'opzione per
   contratti, listini e anagrafiche clienti.
2. **Inventano.** Se la risposta non è in archivio, un LLM risponde lo stesso,
   in modo plausibile e sbagliato.
3. **Non sanno dove stanno i documenti.** I file aziendali vivono su una
   cartella di rete, in un albero che cambia ogni giorno, non in un riquadro di
   caricamento.

ia-in-a-box risponde a tutti e tre: gira offline, **dice "non lo so"** quando
il retrieval non trova niente di abbastanza pertinente, e indicizza
direttamente la cartella di rete, percorso compreso.

---

## Come funziona il retrieval

```
domanda
   │
   ├─ stadio 1  bi-encoder      multilingual-e5-small     → 20 candidati  (veloce, grossolano)
   ├─ stadio 2  cross-encoder   reranker multilingua      → top 5         (lento, preciso)
   ├─ soglia sul punteggio di RERANK  → sotto soglia: "non trovato", l'LLM non viene chiamato
   ├─ espansione del contesto   chunk vicini, o il documento intero se è corto
   ├─ prompt                    percorso + chunk + domanda, citazione obbligatoria
   └─ LLM locale                temperatura 0, risponde solo dai documenti
```

Le scelte che hanno fatto la differenza sui documenti in italiano:

- **Modelli multilingua.** I modelli di embedding e reranking addestrati solo
  sull'inglese producono ordinamenti quasi casuali su testo italiano. Entrambi
  gli stadi usano modelli multilingua.
- **La soglia si applica al punteggio del cross-encoder.** Sull'archivio di
  prova il chunk giusto ottiene circa 0,84 contro meno di 0,01 degli altri: un
  margine abbastanza ampio da astenersi invece di rispondere dal documento
  sbagliato.
- **Il percorso della cartella è contesto.** `Clienti/Bianchi Costruzioni/2026/offerta.pdf`
  dice chi e quando prima ancora del testo. Ogni chunk porta con sé il suo percorso.
- **Chunk vicini.** La voce di listino sta in un chunk e "prezzi IVA esclusa"
  in quello dopo. Allargare il contesto evita risposte corrette ma mutile.
- **Indicizzazione idempotente.** Gli ID dei punti sono deterministici
  (UUIDv5): reindicizzare sovrascrive invece di duplicare.

---

## ver01 e ver02 a confronto

✅ presente · ⚠️ presente ma inadeguato · ❌ assente

| | ver01 | AnythingLLM 1.16.1 | ver02 |
|---|:---:|:---:|:---:|
| Embedding multilingua | ✅ | ⚠️ default inglese | ✅ |
| Reranking cross-encoder multilingua | ✅ | ⚠️ default solo inglese | ✅ |
| Soglia anti-allucinazione sul punteggio di rerank | ✅ | ❌ applicata al coseno | ✅ |
| Percorso della cartella come contesto | ✅ | ❌ solo nome file | ✅ |
| Espansione ai chunk vicini / documento intero | ✅ | ❌ | ✅ |
| Sincronizzazione ricorsiva della cartella di rete, incrementale, rimuove i cancellati | ✅ | ❌ caricamento manuale | ✅ |
| Nessuna chiamata in uscita (telemetria, listino prezzi, hub, download modelli) | ✅ | ❌ | ✅ forzata e verificata |
| OCR per PDF scansionati | ❌ | ✅ | ✅ |
| Utenti, ruoli, permessi | ❌ | ✅ | ✅ |
| Cronologia e thread | ❌ | ✅ | ✅ |
| Spazi separati per reparto | ❌ | ✅ | ✅ |
| API con Swagger, widget incorporabile | ⚠️ 2 rotte | ✅ | ✅ |
| Link dalla citazione al file originale | ✅ | ❌ | ❌ da fare |

I quattro difetti di AnythingLLM che ver02 corregge, con i riferimenti ai file,
sono descritti in [`ver02/LEGGIMI.md`](ver02/LEGGIMI.md) e in
[`ver02/patch/patches.js`](ver02/patch/patches.js).

---

## Struttura del repository

```
ia-in-a-box/
├── ver01/                     RAG scritto da zero (Python)
│   ├── ingestion/             lettori, chunking, indicizzazione, retrieval, RAG
│   ├── backend/               server FastAPI + chat a pagina singola
│   ├── valutazione/           domande di valutazione e script di punteggio
│   ├── data/documenti_test/   documenti di esempio sintetici (dati inventati)
│   └── docker-compose.yml     Qdrant + server llama.cpp
└── ver02/                     appliance basata su AnythingLLM
    ├── patch/                 le 19 modifiche e lo script che le applica
    ├── overlay/               i 17 file nuovi (nessun file di AnythingLLM duplicato)
    ├── scripts/               installazione ed esercizio (bash, macOS)
    ├── config/                .env di esempio e file launchd
    └── docs/                  installazione, architettura, esercizio, taratura
```

---

## Avvio rapido

### ver01 (Windows, Linux o macOS)

Servono Python 3.11+ e Docker.

```bash
cd ver01
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt     # su Linux/macOS: .venv/bin/python
echo "CARTELLA_MODELLI=/percorso/modelli" > .env            # configurazioni per hardware in .env.esempi
.venv/Scripts/python ingestion/scarica_modelli.py           # l'UNICO passo che usa internet
docker compose up -d                                        # Qdrant + LLM locale
.venv/Scripts/python ingestion/ingest.py                    # indicizza data/documenti_test
.venv/Scripts/python backend/main.py                        # http://localhost:8000
```

Diagnosticare una singola domanda, con i punteggi di entrambi gli stadi:

```bash
.venv/Scripts/python ingestion/search.py "quanto costa il quadro elettrico industriale?"
```

Guida completa: [`ver01/README.md`](ver01/README.md).

### ver02 (macOS, Mac mini)

Servono i sorgenti di AnythingLLM 1.16.1, Node.js e
[Ollama](https://ollama.com) installato nativamente (non in Docker: su macOS
Docker non accede alla GPU).

```bash
cd ver02
./scripts/00_prepara.sh /percorso/anything-llm  # costruisce app/ = sorgenti + modifiche + overlay
./scripts/01_installa.sh                        # dipendenze e compilazione
./scripts/03_configura.sh                       # segreti, workspace, marchio
./scripts/02_scarica_modelli.sh                 # l'UNICO passo che usa internet
./scripts/avvia.sh
./scripts/sincronizza.sh                        # indicizza la cartella aziendale
./scripts/verifica_offline.sh                   # dimostra che non parla con l'esterno
```

Poi apri `http://localhost:3001`, crea l'amministratore e **attiva la modalità
multi-utente prima di esporre la macchina sulla rete dell'ufficio**.

Guida completa: [`ver02/docs/INSTALLAZIONE_MAC_MINI.md`](ver02/docs/INSTALLAZIONE_MAC_MINI.md).

---

## Prossimi passi

- [ ] ver02: link dalla citazione al file originale (da portare da ver01)
- [ ] Misure su un Mac mini vero: token/s, tempo della prima indicizzazione, memoria con più utenti
- [ ] Chunking per sezioni (titoli di Word, pagine) invece che a dimensione fissa
- [ ] Domande di aggregazione ("tutti i clienti del 2025") tramite estrazione strutturata

---

## Licenza

Il progetto è distribuito con [licenza MIT](LICENSE).

ver02 modifica [AnythingLLM](https://github.com/Mintplex-Labs/anything-llm) di
Mintplex Labs, anch'esso con licenza MIT. I suoi sorgenti non sono inclusi in
questo repository: `ver02/scripts/00_prepara.sh` li prende in ingresso e la
licenza originale resta in `app/LICENSE`. I modelli di embedding, reranking e
linguistici si scaricano a parte e sono soggetti alle rispettive licenze.
