# ia-in-a-box — ver01

Prototipo di appliance RAG locale, interamente offline. Stato: pipeline completa
(retrieval a due stadi + generazione) utilizzabile sia da riga di comando sia da
interfaccia web.

## Architettura attuale

```
documenti (.txt .md .pdf .docx .pptx .xlsx .xlsm .csv)
   │  ingest.py
   ├─ lettura               lettori.py: un lettore per formato
   ├─ chunking              ~1200 caratteri, blocchi mai tagliati a meta'
   ├─ pulizia               cancella i chunk vecchi del file prima di reinserire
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

# 2. modelli - UNICO passo che richiede internet
.\.venv\Scripts\python.exe ingestion\scarica_modelli.py

# 3. database vettoriale e LLM
docker compose up -d

# 4. indicizzazione
.\.venv\Scripts\python.exe ingestion\ingest.py
```

Dopo il passo 2 la macchina puo' essere scollegata da internet: tutto il resto
funziona offline (vedi "Funzionamento offline").

Il progetto sta in OneDrive, quindi `.venv\` (~1 GB) viene sincronizzato. E'
rigenerabile con `pip install -r requirements.txt`.

I dati di Qdrant **non** stanno piu' nel progetto: vivono nel volume Docker
`qdrant_dati` (vedi "Note operative"). Prima stavano in `qdrant_storage\`, dentro
OneDrive, e la collection da 10.000 documenti si e' corrotta.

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
`.pdf`, `.docx`, `.pptx`, `.xlsx`, `.xlsm`, `.csv`). Rilanciarlo su documenti gia' indicizzati non duplica nulla: gli ID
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
- `backend\static\frontend\` - la pagina che l'utente vede (`index.html`,
  `style.css`, `logo.jpeg`): chat, spie di stato, fonti citate sotto ogni risposta.
  Modifiche a questi file: basta ricaricare la pagina (Ctrl+F5), senza riavviare.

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

Copia i file in `data\documenti_test\` e rilancia `ingest.py`. La cartella si
cambia dal `.env` (`CARTELLA_DOCUMENTI`): presso un cliente punta alla sua
cartella di rete. Deve essere la stessa per `ingest.py` e per il backend,
altrimenti i link nelle risposte non aprono niente.

### Cartelle annidate

La scansione e' **ricorsiva**, e il percorso e' informazione, non un ostacolo:

- `fonte` e' il percorso **relativo** (`Clienti/Bianchi Costruzioni/2026/contratto.pdf`),
  non il nome file: in un archivio vero i `contratto.pdf` sono decine;
- il percorso ripulito va **in testa al chunk** per embedding e reranker
  (`percorso_leggibile` in `search.py`): i nomi generici (`Documenti`,
  `Condivisi`, `Archivio`...) vengono tolti e si tengono gli ultimi
  `LIVELLI_PERCORSO` livelli;
- le cartelle finiscono anche nel payload come lista (`cartelle`), indicizzata:
  serviranno a **filtrare** la ricerca (solo un cliente, solo un anno);
- cartelle nascoste e di sistema (`.git`, `node_modules`, `__pycache__`...) vengono saltate;
- i documenti spariti dal disco vengono **rimossi dall'indice** a ogni esecuzione.

Misurato su un chunk del contratto tipo (l'ART. 4, che non nomina nessun cliente),
domanda "Che contratto abbiamo con Bianchi Costruzioni?":

| Intestazione | Punteggio |
|---|---|
| nessuna | 0.0004 |
| solo nome file | 0.0214 |
| percorso completo grezzo | 0.8892 |
| percorso ripulito | **0.9155** |
| percorso ripulito, ma domanda su un **altro** cliente | 0.0006 |

**Attenzione:** se un file e' archiviato nella cartella sbagliata, eredita il
contesto sbagliato con un peso alto. Il contenuto deve poter contraddire il
percorso: e' un caso da tenere nelle prove.

Sui PDF: funzionano quelli con testo selezionabile (generati da Word, LaTeX,
export digitali). Se il PDF e' la **scansione** di un foglio stampato, PyMuPDF
estrae zero caratteri e lo script lo segnala esplicitamente — servira' l'OCR,
che non e' ancora implementato.

Dashboard Qdrant: http://localhost:6333/dashboard
Collection: http://localhost:6333/dashboard#/collections/doc_multilingual_e5_small
(il nome deriva dal modello di embedding: e' stampato nel banner del backend)

## Formati supportati

Un lettore per formato in `ingestion\lettori.py`. Tutti producono testo con i
blocchi logici (paragrafo, riga di tabella, slide) separati da riga vuota, che
e' il confine rispettato dal chunker.

| Formato | Cosa viene letto |
|---|---|
| `.txt` `.md` | tutto il testo (UTF-8, con ripiego sulla codifica Windows) |
| `.pdf` | solo PDF con testo selezionabile; le scansioni danno zero testo e vengono segnalate |
| `.docx` | paragrafi, titoli (marcati `##`) e tabelle, **nell'ordine del documento** |
| `.pptx` | una sezione per slide: titolo, testi, tabelle, **note del relatore** |
| `.xlsx` `.xlsm` | tutti i fogli, una riga = un blocco; valori calcolati, non formule |
| `.csv` | come Excel; separatore riconosciuto da solo (`;` per gli export italiani) |

### Le tabelle ripetono le intestazioni

Una riga di tabella trasformata in testo semplice perde il significato:

```
Rossi Srl | Padova | 45000 | 2025          <- 45000 cosa?
```

Qui ogni riga porta con se' le intestazioni:

```
[foglio Clienti, riga 3] Cliente: Hotel Laguna Blu | Citta': Venezia | Fatturato 2025 (EUR): 31750
```

Qualunque riga finisca in qualunque chunk resta comprensibile da sola. Effetto
misurato: sulla domanda "quanto ha fatturato Bianchi Costruzioni nel 2025" il
reranker assegna 0,999 al chunk giusto.

### Formati non letti

- `.doc` `.xls` `.ppt` (Office 97-2003): segnalati con l'indicazione di salvarli
  nel formato nuovo. Non vengono ignorati in silenzio.
- file che iniziano con `~$`: sono i temporanei che Office crea mentre un
  documento e' aperto, ignorati.
- qualunque altro formato: segnalato come non gestito.
- un file danneggiato viene segnalato e saltato, senza fermare gli altri.

### Il chunking

Due regole, entrambe introdotte correggendo difetti reali:

1. **Un blocco troppo lungo viene spezzato** (prima per righe, poi per
   caratteri). Prima non succedeva: PyMuPDF restituisce i PDF con a-capo
   singoli, quindi un intero PDF era un solo blocco. Il CV di prova era un chunk
   da 1108 token, ma il modello di embedding ne legge **al massimo 512**: piu' di
   meta' del documento non era mai stata indicizzata. Ora sono 4 chunk.
2. **La sovrapposizione e' fatta di blocchi interi**, mai di caratteri grezzi. Prima
   si ripetevano gli ultimi 200 caratteri, tagliando a meta' riga (il `EUR/ora`
   orfano nel listino). Su una tabella avrebbe separato un importo dal cliente.

`ingest.py` segnala comunque se un chunk supera il limite di token del modello:
tabelle molto dense di numeri possono superarlo anche sotto i 1200 caratteri.

### Intestazione di contesto

Embedding e reranker leggono ogni chunk con in testa `Documento: <nome file>`
(funzione `con_intestazione` in `search.py`). Un chunk preso da meta' documento
non dice di chi o di cosa parla: la seconda pagina di un CV non ripete il nome,
la terza di un contratto non ripete il cliente. Il reranker allora, giustamente,
non lo collega a una domanda che li nomina. Misurato su "Cosa fa nella vita
<persona>?": miglior punteggio da **0.07** (sotto soglia, "non trovato") a **0.33**.

Il payload `testo` resta pulito. **Cambiare l'intestazione impone di reindicizzare.**

### Espansione del contesto: l'informazione sparsa su piu' chunk

Il reranker sceglie i chunk; all'LLM pero' si passa di piu' (`espandi_contesto`
in `search.py`):

| Documento | Cosa legge l'LLM |
|---|---|
| corto (<= `DOCUMENTO_INTERO_MAX_CHUNK`, default 6 chunk) | il documento **intero** |
| lungo | i chunk trovati **+ `VICINI`** prima e dopo (default 1), i salti segnati con `[...]` |
| oltre `BUDGET_CONTESTO` caratteri (default 12000) | solo i chunk trovati |

Il collegamento tra chunk esiste gia' nel payload: `fonte` + `indice_chunk`. I
vicini del chunk #5 sono #4 e #6 dello stesso file, letti con un filtro, senza
ricerca vettoriale. Chunk consecutivi vengono uniti togliendo la sovrapposizione
(verificato: la ricostruzione coincide col testo originale su tutti i documenti).

L'espansione **non** cambia la decisione se rispondere: quella resta a reranker
e soglia. Un documento entra nel prompt solo se almeno un suo chunk supera la soglia.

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
- **I dati di Qdrant** stanno nel volume Docker `qdrant_dati`, non in una
  cartella del progetto. Sopravvivono a `docker compose down` e ai riavvii; li
  cancella solo `docker compose down -v`. Sono rigenerabili: per ripartire puliti
  si cancella la collection e si rilancia `ingest.py`.

  Perche' non una cartella: con `./qdrant_storage` montata da Windows dentro
  OneDrive, Qdrant avvisava *"Unrecognized filesystem - cannot guarantee data
  safety"*, e la collection da 10.000 documenti si e' corrotta (l'indice del campo
  `cartelle` illeggibile: Qdrant andava in crash all'avvio, trascinando giu' anche
  le altre collection). **Regola per l'appliance: il database su un disco locale
  del sistema Linux, mai su cartelle sincronizzate o di rete.**
- **La versione di Qdrant e' fissata** (`qdrant/qdrant:v1.19.1`), non `latest`:
  un riavvio non deve poter cambiare versione da solo. Si aggiorna di proposito,
  dopo averla provata.
- **Reindicizzare un file e' sicuro**: prima di inserire i nuovi chunk, `ingest.py`
  cancella tutti quelli esistenti con la stessa `fonte` (c'e' un indice su quel
  campo). Niente duplicati e niente chunk orfani, anche se il documento si
  accorcia o cambia il modo di spezzarlo. Gli ID restano deterministici (uuid5
  su `nomefile:indice`).

## Cambiare i modelli

I tre modelli si sostituiscono in tre modi diversi, con vincoli diversi.

### 1. Embedding (bi-encoder) - il piu' invasivo

Nel `.env`:

```
MODELLO_EMBEDDING=BAAI/bge-m3
```

poi:

```powershell
python ingestion\scarica_modelli.py   # con internet, una volta
python ingestion\ingest.py            # reindicizza TUTTO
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

Nel `.env`:

```
MODELLO_RERANKER=jinaai/jina-reranker-v2-base-multilingual
```

poi `python ingestion\scarica_modelli.py` (con internet, una volta).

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

**Nessuno script contatta internet, a parte `scarica_modelli.py`.**

### Come funziona

I modelli si caricano da una **cartella locale**, mai per nome:

```python
SentenceTransformer("intfloat/multilingual-e5-small")
    # un NOME: la libreria lo risolve su HuggingFace -> rete

SentenceTransformer("C:/Users/mocha/dev/models/intfloat--multilingual-e5-small")
    # una CARTELLA: la libreria legge i file e basta -> nessuna rete
```

Il meccanismo sta in `ingestion/modelli.py`:

- `percorso_modello(nome)` trasforma il nome del `.env` nella cartella locale
  (il `/` diventa `--`). Se la cartella non c'e' **si ferma** con un messaggio che
  indica di lanciare `scarica_modelli.py`, invece di tentare il download;
- imposta per default `HF_HUB_OFFLINE=1` e `TRANSFORMERS_OFFLINE=1`, come seconda
  barriera. Deve essere importato **prima** di `sentence_transformers`, perche'
  quelle variabili vengono lette al momento dell'import.

Tutti i modelli stanno in `CARTELLA_MODELLI` (nel `.env`):

```
C:\Users\mocha\dev\models\
  intfloat--multilingual-e5-small\       embedding      ~470 MB
  BAAI--bge-reranker-v2-m3\              reranker       ~2,1 GB
  Qwen3-4B-Instruct-2507-Q4_K_M.gguf     LLM            ~2,3 GB
```

La cartella e' autosufficiente: si puo' preparare su una macchina connessa e
copiare con una chiavetta su quella del cliente.

### Aggiungere o cambiare un modello

1. cambia il nome nel `.env`
2. `python ingestion\scarica_modelli.py` (con internet)
3. riavvia cio' che lo usa

`scarica_modelli.py` salta i modelli gia' presenti, quindi rilanciarlo e' innocuo.

### Verificato

Pipeline completa (`rag.py`) eseguita con:

- **nessuna** variabile offline impostata nel terminale;
- la cache di HuggingFace (`HF_HOME`) puntata su una **cartella vuota**;
- `socket.connect` e `socket.create_connection` intercettati per registrare ogni
  connessione TCP.

Risultato: risposta corretta, **6 connessioni tutte verso localhost / ::1**,
nessuna destinazione esterna, **zero file** scritti nella cache di HuggingFace.
Quindi il sistema non dipende ne' dalla rete ne' dalla cache di HuggingFace.

Il backend lo conferma all'avvio: `modalita' offline: SI`.

### Attenzione: questa macchina di sviluppo NON e' air-gapped

Il progetto sta dentro OneDrive, quindi `data\` (i documenti) viene
sincronizzato sui server Microsoft. L'indice di Qdrant (i vettori **e il testo
integrale di ogni chunk**) ora sta nel volume Docker, fuori da OneDrive; la vecchia
cartella `qdrant_storage\` pero' esiste ancora con il suo contenuto, finche' non
viene cancellata.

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
- [ ] Chunking per sezioni (titoli di Word, pagine) invece che per dimensione
- [ ] Domande di aggregazione ("tutti i clienti"): estrazione strutturata in una tabella SQL
- [ ] Autenticazione e permessi sui documenti (bloccante prima di BACKEND_HOST=0.0.0.0)
