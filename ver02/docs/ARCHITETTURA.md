# Architettura di INABOX ver02

Documento per chi deve **mantenere** o **valutare** il sistema: cosa gira,
dove passano i dati, e perché ogni pezzo è lì.

---

## 1. I processi

Sul Mac mini girano **tre processi**, tutti in ascolto solo su `localhost`
tranne il primo:

```
   browser del dipendente
            │  http(s)  :3001
            ▼
   ┌────────────────────────────────────────────┐
   │  server         (Node, app/server)         │
   │  - API e chat                              │
   │  - frontend compilato (server/public)      │
   │  - database SQLite (utenti, chat, doc)     │
   │  - indice vettoriale LanceDB               │
   │  - embedding + reranking (ONNX, in-process)│
   └───────┬──────────────────────┬─────────────┘
           │ :8888                │ :11434
           ▼                      ▼
   ┌───────────────┐      ┌──────────────────┐
   │  collector    │      │  Ollama          │
   │  PDF/Word/    │      │  modello         │
   │  Excel → testo│      │  linguistico     │
   └───────┬───────┘      └──────────────────┘
           │ sola lettura
           ▼
   /Volumes/Condivisi/Documenti     (cartella di rete del cliente)
```

**Perché separati.** La conversione di un PDF da 300 pagine occupa un core per
decine di secondi: dentro lo stesso processo del server bloccherebbe le
risposte di chi sta chattando. Ollama è separato perché è l'unico pezzo che ha
bisogno della GPU e perché così si può sostituire (oMLX, vLLM su un server con
scheda Nvidia) **senza toccare una riga di codice**: parla un'API compatibile
con quella di OpenAI, esattamente come in ver01.

---

## 2. Il percorso di un documento

```
file sulla cartella di rete
   │
   │  inabox-sincronizza.js  — scansione ricorsiva
   │  salta: ~$temporanei, .doc/.xls/.ppt, file >50 MB, cartelle di sistema
   │  confronta data+dimensione con lo stato precedente
   ▼
copia nella hotdir del collector      ← l'originale non viene MAI toccato
   │
   │  collector  — PDF/Word/Excel/PowerPoint → testo
   │  title = PERCORSO RELATIVO, non nome file
   ▼
JSON in storage/documents/custom-documents/
   │
   │  TextSplitter  — chunk da ~1000 caratteri
   │  in testa a ogni chunk:
   │     <document_metadata>
   │     sourceDocument: Clienti > Bianchi Costruzioni > 2026 > contratto.pdf
   │     </document_metadata>
   ▼
embedding (multilingual-e5-small, prefisso "passage: ")
   ▼
LanceDB  (file su disco in storage/lancedb)
```

Il punto che conta è l'**intestazione di percorso**. In un archivio aziendale la
cartella dice ciò che il documento dà per scontato: il contratto tipo dentro
`Clienti/Bianchi Costruzioni/` non ripete mai il nome del cliente, perché chi lo
apre sa già dove si trova. Il modello no, se non glielo diciamo.

Misurato in ver01 su un chunk che non nomina nessun cliente, con la domanda
"Che contratto abbiamo con Bianchi Costruzioni?":

| intestazione del chunk | punteggio |
|---|---|
| nessuna | 0.0004 |
| solo nome file | 0.0214 |
| percorso ripulito | **0.9155** |
| percorso di un cliente **sbagliato** | 0.0006 |

L'ultima riga è quella che conta: il percorso è *informazione*, non rumore —
aiuta quando è pertinente e non danneggia quando non lo è.

---

## 3. Il percorso di una domanda

```
domanda del dipendente
   │
   ├─ embedding (prefisso "query: ")
   │
   ├─ STADIO 1 — bi-encoder: LanceDB restituisce 30 candidati per coseno
   │     veloce (~50 ms), impreciso: giudica somiglianza, non pertinenza
   │
   ├─ STADIO 2 — cross-encoder: ogni candidato è riletto INSIEME alla domanda
   │     lento (~0,25 s ogni 10 documenti), preciso
   │
   ├─ SOGLIA sul punteggio di rerank        ←── il cancello anti-allucinazione
   │     nessuno passa?  →  l'LLM NON viene interrogato
   │                        risposta: "Non ho trovato informazioni…"
   │
   ├─ i primi 6 chunk sopravvivono
   │
   ├─ ESPANSIONE — ogni chunk viene allargato ai suoi vicini nello stesso
   │     documento (o al documento intero, se è corto), entro un budget di
   │     caratteri. Le citazioni restano quelle dei chunk trovati.
   │
   └─ LLM (Ollama, temperatura 0) → risposta in streaming + citazioni cliccabili
```

### Perché due stadi e non uno

Il bi-encoder trasforma domanda e documento in due vettori **separatamente**, e
poi li confronta: è velocissimo e scala a milioni di chunk, ma non ha mai visto
la domanda e il documento *insieme*. Il cross-encoder li legge insieme in un
unico passaggio: capisce la pertinenza, ma costa un'inferenza per candidato,
quindi si può applicare solo a una lista corta.

I due stadi insieme danno la precisione del secondo alla scala del primo. Il
primo stadio deve però essere **abbondante**: se il chunk giusto non entra nei
30 candidati, è perso per sempre. Il reranker può riordinare, non può
recuperare ciò che non ha ricevuto.

### Il cancello anti-allucinazione

È la modifica più importante di ver02, e vale la pena di essere precisi.

AnythingLLM, in modalità rerank, fa questo
(`utils/vectorDbProviders/lance/index.js`):

```js
rerankResults.forEach((item) => {
  if (this.distanceToSimilarity(item._distance) < similarityThreshold)
    return;                       // ← la soglia guarda il COSENO
  ...
  const score = item?.rerank_score || this.distanceToSimilarity(item._distance);
```

Il punteggio del cross-encoder viene usato per **ordinare** e per essere
mostrato, ma il filtro guarda la similarità coseno. Conseguenza: su una domanda
di cui in archivio non esiste risposta, i primi chunk per coseno superano
comunque una soglia coseno bassa, arrivano all'LLM, e l'LLM — che è un ottimo
scrittore — ci costruisce sopra una risposta verosimile, **con tanto di
citazione a un documento che non dice quella cosa**.

Per un assistente aziendale questo non è un difetto di qualità: è il difetto
che rende il prodotto invendibile alla seconda dimostrazione.

In ver02 (`utils/inabox/retrieval.js`) la soglia torna al punteggio del
reranker. Se nessun chunk la supera, l'LLM non viene interpellato: è più solido
che chiedergli di non inventare, perché non gli si dà la parola.

### L'espansione del contesto

Il reranker sceglie i **chunk**, ma un'informazione aziendale sta quasi sempre
a cavallo di più chunk dello stesso documento: la voce del listino in uno e il
"prezzi IVA esclusa" in quello dopo; l'articolo del contratto in uno e la sua
deroga tre paragrafi più giù.

AnythingLLM passa all'LLM esattamente i chunk trovati e niente altro. La
funzione che sembra fare questo, `fillSourceWindow`, in realtà recupera
citazioni dalle **chat precedenti**, non i pezzi vicini dello stesso documento.
Ne escono risposte formalmente corrette e mutile: *"il prezzo è 450 EUR"*
senza il *"a unità, per ordini sopra le 10 unità"* che stava nel chunk dopo.

Il collegamento fra i chunk esiste già nei metadati, senza bisogno di grafi:
`inabox_doc` dice da quale documento viene un chunk e `inabox_chunk` in che
posizione. I vicini del chunk #3 sono il #2 e il #4, e LanceDB li restituisce
con un filtro, senza una seconda ricerca vettoriale
(`utils/inabox/espansione.js`).

| documento | cosa legge l'LLM |
|---|---|
| corto (≤ 6 chunk) | tutto intero |
| lungo | i chunk trovati ± 1 vicino |
| se si sfora il budget di 24.000 caratteri | solo i chunk trovati |

L'allineamento con le fonti resta 1:1, quindi **le citazioni mostrate
all'utente non cambiano**: viene allargato ciò che l'LLM legge, non ciò che
l'utente vede citato.

---

## 4. I diciassette file nuovi e le diciannove modifiche

Tutto ciò che è INABOX sta in due posti:

**`overlay/`** — file nuovi, che non esistono in AnythingLLM:

| file | cosa fa |
|---|---|
| `server/utils/inabox/config.js` | tutti i parametri INABOX in un posto solo |
| `server/utils/inabox/offline.js` | blocco delle uscite di rete, verifica modelli su disco |
| `server/utils/inabox/percorso.js` | percorso di cartella → intestazione leggibile |
| `server/utils/inabox/retrieval.js` | soglia sul rerank, numero di candidati |
| `server/utils/inabox/espansione.js` | dai chunk trovati ai pezzi di documento da leggere |
| `server/utils/inabox/workspace.js` | default aziendali e prompt di sistema |
| `server/utils/inabox/avvio.js` | il riquadro diagnostico all'avvio |
| `server/scripts/inabox-sincronizza.js` | sincronizzazione della cartella di rete |
| `server/scripts/inabox-diagnostica-retrieval.js` | taratura della soglia |
| `server/scripts/inabox-scarica-modelli.js` | scaricamento una tantum |
| `server/scripts/inabox-prepara-workspace.js` | creazione/riallineamento workspace |
| `server/scripts/inabox-marchio.js` | logo, nome, messaggi suggeriti |
| `frontend/src/inabox.css` | tema INABOX (variabili CSS) |
| `frontend/index.html` | titolo, lingua, niente meta verso l'esterno |
| `frontend/public/manifest.json`, `robots.txt` | PWA e nessuna indicizzazione |
| `server/storage/assets/inabox-logo.jpeg` | il logo |

**`patch/patches.js`** — le 19 modifiche ai file di AnythingLLM, ognuna con il
suo perché. `node patch/applica.js --elenco` le stampa tutte.

### Perché non un fork copiato

AnythingLLM è un progetto di alcune migliaia di file, in sviluppo attivo e con
rilasci frequenti.
Un fork copiato è leggibile il primo giorno e ingestibile al terzo
aggiornamento: nessuno sa più quali righe sono nostre e quali erano già lì.

Con l'elenco dichiarativo:

* si vede a colpo d'occhio **tutto** ciò che cambiamo;
* se un aggiornamento tocca una riga che modifichiamo, l'ancora non combacia e
  `aggiorna.sh` **si ferma prima di toccare l'installazione**, dicendo quale
  file e perché. Il problema si scopre in laboratorio, non dal cliente;
* la revisione del codice da parte del cliente o di un suo consulente dura
  mezz'ora invece di una settimana. Su una vendita a un'azienda che tiene ai
  propri dati, questa è una leva commerciale, non un dettaglio tecnico.

---

## 5. Dove stanno i dati

Tutto sotto `STORAGE_DIR`, che **deve essere `app/server/storage`** — non è
una preferenza, è un vincolo di AnythingLLM:

* il percorso del database SQLite è scritto dentro `prisma/schema.prisma`
  (`file:../storage/anythingllm.db`) e **non guarda `STORAGE_DIR`**;
* `utils/files/index.js` ricava la cartella di scambio del collector come
  `STORAGE_DIR/../../collector/hotdir`.

Puntando `STORAGE_DIR` altrove, database e indice finiscono in due posti
diversi e il caricamento di documenti dall'interfaccia smette di funzionare
senza un errore comprensibile. Per usare un altro disco si sposta la cartella e
si lascia un collegamento simbolico al suo posto; `03_configura.sh` e il
riquadro di avvio segnalano la discrepanza se qualcuno la introduce.

| cartella | contenuto | se si perde |
|---|---|---|
| `anythingllm.db` | utenti, chat, elenco documenti, impostazioni | si riparte dalla configurazione |
| `lancedb/` | l'indice vettoriale | si rigenera con `sincronizza.sh --forza` (ore) |
| `documents/` | i documenti convertiti in testo | si rigenerano |
| `models/` | embedding e reranker | si riscaricano (serve internet) |
| `assets/` | il logo | — |
| `inabox-sync.json` | quali file sono indicizzati e in quale versione | la sincronizzazione successiva rifà tutto |

**Gli originali non stanno qui**: restano sulla cartella di rete del cliente,
che INABOX apre in sola lettura. La copia di sicurezza dei documenti resta un
problema del cliente, come prima; la nostra riguarda solo `STORAGE_DIR`.

---

## 6. Cosa esce dalla macchina

Con `INABOX_OFFLINE=true` e un motore locale: **niente**.

I quattro punti da cui AnythingLLM esce di sua iniziativa, e come sono chiusi:

| uscita | quando | come è chiusa |
|---|---|---|
| `models.dev/api.json` (listino prezzi) | all'avvio, ogni 3 giorni | `#refresh()` esce subito in modalità offline |
| PostHog (telemetria) | a ogni evento | `Telemetry.client()` restituisce `null` |
| `hub.anythingllm.com` (Community Hub) | su richiesta dell'amministratore | le rotte non vengono registrate |
| `huggingface.co` / CDN Mintplex (modelli) | al primo uso di un modello mancante | `env.allowRemoteModels = false` |

`./scripts/verifica_offline.sh` controlla tutti e quattro, più le connessioni
realmente aperte dai processi (`lsof`) e la presenza dei modelli su disco.

**La prova definitiva resta una sola**: staccare il cavo verso internet
lasciando la sola LAN dell'ufficio, e fare una domanda. Va fatta davanti al
cliente, in fase di collaudo, e messa a verbale.
