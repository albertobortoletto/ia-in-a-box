# ia-in-a-box — ver01

Prototipo di appliance RAG locale, interamente offline. Stato: pipeline completa
(retrieval a due stadi + generazione) utilizzabile sia da riga di comando sia da
interfaccia web.

## Architettura attuale

```
documenti (.txt/.pdf)
   │  ingest.py
   ├─ estrazione testo      PyMuPDF
   ├─ chunking              ~1200 caratteri, overlap 200
   ├─ embedding             intfloat/multilingual-e5-small (384 dim)
   └─ scrittura             Qdrant (container Docker, porta 6333)

domanda
   │  search.py (solo retrieval)  /  rag.py (retrieval + risposta)
   ├─ stadio 1  bi-encoder     e5-small        -> 20 candidati   (veloce, impreciso)
   ├─ stadio 2  cross-encoder  bge-reranker-v2-m3 -> top 5       (lento, preciso)
   ├─ soglia    rerank >= 0.1, altrimenti "non trovato"        (anti-allucinazione)
   ├─ prompt    system + chunk + domanda, concatenati
   └─ LLM       Qwen3-4B-Instruct Q4_K_M via llama.cpp (porta 8080)
```

I due script di query condividono la funzione `recupera()` definita in
`search.py`: `search.py` ne mostra i punteggi (serve a capire e a diagnosticare),
`rag.py` ne usa il risultato per costruire il prompt.

## Prerequisiti

- Docker Desktop (motore attivo)
- Python 3.11+

## Setup su una macchina nuova

```powershell
# 1. virtualenv
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. database vettoriale
docker compose up -d

# 3. indicizzazione
.\.venv\Scripts\python.exe ingestion\ingest.py
```

Il progetto sta in OneDrive, quindi `.venv\` (~1 GB) e `qdrant_storage\` vengono
sincronizzati. Se in futuro dovessero comparire conflitti di sincronizzazione o
errori di file bloccati, sono queste due cartelle la causa: entrambe sono
rigenerabili (la prima con `pip install -r`, la seconda rilanciando `ingest.py`).

### Con GPU NVIDIA

PyTorch va installato nella build CUDA: su Windows `pip install torch` scarica
di default la versione **solo CPU** e i modelli girerebbero su processore senza
alcun errore visibile.

```powershell
pip install torch --index-url https://download.pytorch.org/whl/cu126
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Se stampa `False`, sta usando la CPU.

## Uso

### 1. Apri il terminale nella cartella del progetto

In VS Code: **Terminal -> New Terminal**. Oppure da PowerShell:

```powershell
cd "C:\Users\mocha\OneDrive - Università degli Studi di Padova\Desktop\personale\ia_in_a_box\ver01"
```

### 2. Attiva il virtualenv

Una volta per ogni finestra di terminale:

```powershell
.\.venv\Scripts\Activate.ps1
```

Il prompt diventa `(.venv) PS C:\...`. Da quel momento `python` e' quello del
progetto e non quello di sistema.

> Se PowerShell rifiuta con un errore sulla *execution policy*, salta questo
> passo e usa ovunque `.\.venv\Scripts\python.exe` al posto di `python`.
> Il Python di sistema **non** ha le librerie: lanciando `python ingest.py`
> senza venv attivo lo script muore subito con `ModuleNotFoundError`.

### 3. Verifica che Qdrant sia acceso

```powershell
docker compose ps      # deve comparire "qdrant ... Up"
docker compose up -d   # se non c'e'
```

### 4. Indicizza

```powershell
python ingestion\ingest.py
```

Legge tutto quello che sta in `data\documenti_test\` (formati: `.txt`, `.md`,
`.pdf`). Rilanciarlo su documenti gia' indicizzati non duplica nulla: gli ID
sono deterministici, i punti vengono sovrascritti. Nella dashboard non vedrai
cambiare niente, ed e' corretto.

### 5. Interroga

Solo retrieval, con i punteggi in chiaro (per capire e diagnosticare):

```powershell
python ingestion\search.py "quanto costa il quadro elettrico industriale?"
```

Pipeline completa, con la risposta generata dall'LLM:

```powershell
python ingestion\rag.py "quanto pago 3 quadri QE-500 da rivenditore?"
```

`rag.py` richiede il container `llm` acceso. Il primo avvio carica ~2,5 GB di
modello in RAM e richiede un minuto: segui con `docker compose logs -f llm` e
aspetta la riga che dice che il server e' in ascolto.

### 6. Visualizza

```powershell
python ingestion\visualizza.py                                  # riprende le ultime domande fatte
python ingestion\visualizza.py "prima domanda" "seconda domanda" # oppure domande esplicite
```

Genera `visualizzazione.html` e lo apre nel browser: chunk e domande proiettati
in 2D, piu' la tabella dei coseni reali a 384 dimensioni.

Senza argomenti riprende le **ultime 6 domande poste con `search.py`**, quindi il
flusso naturale e':

```powershell
python ingestion\search.py "prima domanda"
python ingestion\search.py "seconda domanda"
python ingestion\visualizza.py            # le ritrova entrambe
```

Funziona perche' `search.py` appende ogni domanda a `data\storico_domande.txt`.
Serve un file perche' i due script sono **processi separati**: senza uno stato
su disco, l'uno non sa nulla di cosa e' stato chiesto all'altro. E' la versione
minimale di quello che nel backend fara' Postgres (utenti, sessioni, cronologia).

Per ripartire da zero basta cancellare quel file.

### 7. Interfaccia web (backend + frontend)

```powershell
python backend\main.py
```

Poi apri **http://localhost:8000**.

A differenza degli script, questo processo **resta acceso**: carica i modelli una
volta sola all'avvio (~4s) e poi risponde a tutte le domande senza ricaricarli.
E' la differenza fra 60 secondi a domanda e 45.

- `backend\main.py`  - FastAPI: tiene i modelli in RAM, espone `/api/domanda`
  (risposta in streaming) e `/api/salute` (stato dei servizi)
- `backend\static\index.html` - la pagina che l'utente vede: chat, spie di
  stato, fonti citate sotto ogni risposta

La logica NON e' duplicata: il backend importa `recupera()` da `search.py` e
`costruisci_prompt()` da `rag.py`. Gli script restano utili per diagnosticare.

Per fermarlo: Ctrl+C nel terminale.

### 8. Ispezionare un modello GGUF

```powershell
python ingestion\ispeziona_gguf.py              # il modello di default
python ingestion\ispeziona_gguf.py --tensori    # con il catalogo dei tensori
python ingestion\ispeziona_gguf.py "C:\percorso\altro.gguf"
```

Legge solo l'intestazione del file, senza caricarlo in memoria: licenza e
provenienza (serve prima di rivendere un modello), architettura, tokenizer,
schema di quantizzazione e catalogo dei tensori.

### Aggiungere documenti propri

Copia i file in `data\documenti_test\` e rilancia `ingest.py`.

Sui PDF: funzionano quelli con testo selezionabile (generati da Word, LaTeX,
export digitali). Se il PDF e' la **scansione** di un foglio stampato, PyMuPDF
estrae zero caratteri e lo script lo segnala esplicitamente — servira' l'OCR,
che non e' ancora implementato.

Dashboard Qdrant: http://localhost:6333/dashboard
Collection: http://localhost:6333/dashboard#/collections/documenti_aziendali

## Porte occupate

Sintomo tipico all'avvio del backend:

```
[WinError 10048] Di norma e' consentito un solo utilizzo di ogni indirizzo di socket
only one usage of each socket address is normally permitted
```

Significa che **un altro processo sta gia' ascoltando su quella porta**. Ogni porta
puo' essere occupata da un solo processo alla volta.

Cause tipiche: un backend rimasto acceso in un altro terminale, o una sessione
precedente chiusa male.

### Chi occupa una porta

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen
```

Il campo `OwningProcess` e' il PID. Per sapere che programma sia:

```powershell
Get-Process -Id <PID>
```

### Tutte e tre le porte del progetto in un colpo

```powershell
foreach ($p in 8000,8080,6333) { $c = @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue); if ($c) { "{0} -> PID {1} ({2})" -f $p, $c[0].OwningProcess, (Get-Process -Id $c[0].OwningProcess).ProcessName } else { "$p libera" } }
```

### Terminare il processo

```powershell
Stop-Process -Id <PID> -Force
```

### GUARDA IL NOME PRIMA DI UCCIDERE

| Porta | Processo atteso | Si puo' terminare? |
|---|---|---|
| 8000 | `python3.13` | si', e' il backend |
| 8080 | `wslrelay` | **NO** - e' Docker che inoltra llama.cpp |
| 6333 | `wslrelay` | **NO** - e' Docker che inoltra Qdrant |

`wslrelay` e' il processo con cui Docker Desktop espone le porte dei container
verso Windows. Terminarlo spegne i container. Per fermare quei servizi si usa:

```powershell
docker compose stop llm      # oppure  docker compose stop qdrant
```

Se il processo e' `python3.13` ma non sei sicuro che sia il tuo, controlla cosa
stava eseguendo prima di terminarlo:

```powershell
Get-CimInstance Win32_Process -Filter "ProcessId = <PID>" | Select-Object CommandLine
```

### Cambiare porta invece di liberarla

Nel `.env`:

```
BACKEND_PORT=8001
```

Utile quando due persone lavorano sulla stessa macchina, o per tenere due
versioni del backend accese insieme e confrontarle.

Attenzione: cambiare la porta nel messaggio stampato all'avvio non basta, e'
`BACKEND_PORT` che comanda.

### Le porte del progetto

| Porta | Servizio | Dove gira |
|---|---|---|
| 8000 | backend FastAPI + frontend | Python, su Windows |
| 8080 | llama.cpp (LLM) | container Docker |
| 6333 | Qdrant (API REST) | container Docker |
| 6334 | Qdrant (gRPC) | container Docker |

## Note operative

- **Cambiare modello di embedding** implica ricreare la collection: la
  dimensione dei vettori e' fissata alla creazione (384 per e5-small, 1024 per
  bge-m3). Vettori di dimensione diversa vengono rifiutati.
- **I dati di Qdrant** stanno in `qdrant_storage/` dentro il progetto e
  sopravvivono a `docker compose down`. Per ripartire puliti basta cancellare
  la cartella e rilanciare `ingest.py`.
- **Gli ID dei punti sono deterministici** (uuid5 su `nomefile:indice`), quindi
  rilanciare `ingest.py` sovrascrive invece di duplicare. Limite noto: se un
  documento si accorcia, i chunk in eccesso restano orfani.

## Cambiare i modelli

I tre modelli si sostituiscono in tre modi diversi, con vincoli diversi.

### 1. Embedding (bi-encoder) - il piu' invasivo

```powershell
$env:MODELLO_EMBEDDING = "BAAI/bge-m3"
python ingestion\ingest.py      # reindicizza TUTTO
```

Due cose si adattano da sole:

- i **prefissi**: i modelli E5 vogliono "query: " e "passage: ", bge-m3 e gli
  altri no. La tabella sta in `PREFISSI` dentro `search.py`;
- il **nome della collection**, che deriva dal modello (`doc_bge_m3`), cosi'
  indici con embedding diversi convivono e si possono confrontare.

Vincolo: la dimensione dei vettori e' fissata alla creazione della collection.
Se provi a scrivere vettori di dimensione diversa in una collection esistente,
`ingest.py` se ne accorge e ti dice cosa fare, invece di fallire con un errore
oscuro di Qdrant.

Costo: reindicizzare tutto l'archivio del cliente.

### 2. Reranker (cross-encoder) - facile, ma va ritarata la soglia

```powershell
$env:MODELLO_RERANKER = "jinaai/jina-reranker-v2-base-multilingual"
```

Nessuna reindicizzazione: il reranker non tocca il database, legge il testo dal
payload. **Ma va ritarata `SOGLIA_RILEVANZA`**: reranker diversi usano scale di
punteggio diverse, e una soglia sbagliata o blocca risposte legittime o lascia
passare rumore. Usa `search.py` su domande a risposta nota per trovare il valore.

### 3. LLM - scarica il GGUF e cambia il docker-compose

1. Scarica il file (esempio con Qwen3-30B-A3B):

```powershell
python -c "from huggingface_hub import hf_hub_download; hf_hub_download(repo_id='unsloth/Qwen3-30B-A3B-GGUF', filename='Qwen3-30B-A3B-Q4_K_M.gguf', local_dir='C:/Users/mocha/dev/models')"
```

2. In `docker-compose.yml`, sostituisci il nome del file nella riga `-m /models/...`
3. Riavvia: `docker compose up -d llm`, poi segui con `docker compose logs -f llm`

Prima di adottarlo, controlla licenza e architettura:

```powershell
python ingestion\ispeziona_gguf.py "C:/Users/mocha/dev/models/nuovo.gguf"
```

**Quanta memoria serve**: peso del file + KV cache (dipende da `-c` e dal numero
di slot paralleli).

**Quanto andra' veloce**: per i modelli DENSI vale

    token/s  ~  banda di memoria / dimensione del modello

Per i **MoE** il divisore sono i parametri ATTIVI, non quelli totali. Un
Qwen3-30B-A3B occupa ~17 GB ma ne attiva ~3B per token: genera alla velocita' di
un modello da 3B con la qualita' di uno da 30B. E' il motivo per cui i MoE sono
particolarmente interessanti su hardware con poca banda di memoria (Mac, CPU).

Fuori portata: **Kimi K3** (2,8T parametri, 1,56 TB di pesi) richiede un cluster
con ~1,6 TB di memoria aggregata. In un MoE ogni esperto deve comunque risiedere
da qualche parte: la sparsita' accelera l'inferenza, non riduce la memoria.

## Note sui modelli

- `bge-reranker-base` **non** e' multilingua (inglese/cinese): su italiano
  produce ranking sostanzialmente casuali. Serve `bge-reranker-v2-m3`.
  Sintomo diagnostico: score tutti ammassati vicino a zero.
- La soglia `SOGLIA_RILEVANZA = 0.1` e' tarata su questi documenti di test
  (chunk corretto ~0.84, tutti gli altri sotto 0.01). Va ritarata sui dati
  reali di ogni cliente.

## Funzionamento offline (air-gapped)

Durante una query nessun dato lascia la macchina: gli unici indirizzi contattati
sono `localhost:6333` (Qdrant) e `localhost:8080` (llama.cpp).

**Ma di default non e' completamente offline.** `sentence-transformers` a ogni
caricamento interroga HuggingFace per verificare se esiste una versione piu'
recente del modello. Il modello non viene riscaricato (e' in cache), ma la
chiamata di rete parte. Sintomo: il messaggio "Xet Storage is enabled for this
repo..." stampato a ogni esecuzione.

Per sopprimerla:

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
```

Verificato due volte:

1. con queste variabili la pipeline completa funziona identica e il messaggio
   sparisce;
2. sostituendo `socket.connect` e `socket.create_connection` con versioni che
   registrano ogni tentativo di connessione TCP, una query completa apre
   **6 connessioni, tutte verso localhost** (`:6333` Qdrant, `:8080` llama.cpp).
   Nessuna destinazione esterna.

Lo script di audit e' riproducibile: intercettando le primitive socket, qualsiasi
libreria che tentasse una chiamata verso l'esterno comparirebbe nell'elenco.

**Sull'appliance consegnata al cliente vanno impostate sempre**, sia per la
promessa commerciale (nessun traffico uscente osservabile da un firewall) sia
perche' su una macchina realmente isolata quelle chiamate andrebbero in timeout,
rallentando ogni avvio. In sviluppo invece conviene lasciarle disattivate,
altrimenti non si possono scaricare modelli nuovi.

### Attenzione: questa macchina di sviluppo NON e' air-gapped

Il progetto sta dentro OneDrive, quindi `data\` (i documenti) e
`qdrant_storage\` (i vettori **e il testo integrale di ogni chunk** nel payload)
vengono sincronizzati sui server Microsoft.

Irrilevante sui documenti finti di test. Ma prima di indicizzare documenti reali
di un cliente o dati personali, spostare il progetto fuori da OneDrive: caricarli
sul cloud contraddice esattamente cio' che il prodotto promette.
Sull'appliance (Linux, senza OneDrive) il problema non si pone.

## Difese contro le allucinazioni

Sono due, indipendenti:

1. **Soglia di rilevanza** (`rag.py`): se nessun chunk supera `SOGLIA_RILEVANZA`
   l'LLM non viene interrogato affatto. Garanzia strutturale.
2. **Regole nel system prompt**: il modello deve dichiarare quando un dato non
   c'e'. Verificato aggirando la soglia a mano: su "quanto costa il QE-700"
   (prodotto inesistente) risponde che non e' nei documenti invece di stimarlo.

Margine osservato sul caso limite: chunk del listino contro domanda sul QE-500
(esistente) -> rerank 0.5988; stessa domanda sul QE-700 (inesistente) -> 0.0894.
Il cross-encoder distingue un codice prodotto presente da uno assente, ma il
margine dalla soglia (0.1) e' di appena 0.006: e' il motivo per cui la seconda
difesa serve davvero.

## Da fare

- [ ] OCR per PDF scansionati (Docling / Surya)
- [ ] Chunking strutturale invece che a conteggio caratteri
- [ ] Cancellazione per fonte prima del reinserimento (chunk orfani)
- [ ] Backend FastAPI + frontend
