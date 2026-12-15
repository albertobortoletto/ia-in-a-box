# INABOX ver02 — assistente documentale aziendale

Assistente che risponde alle domande dei dipendenti **basandosi solo sui
documenti dell'azienda**, girando **interamente su un Mac mini** in ufficio.
Nessun dato lascia la rete aziendale: né i documenti, né le domande, né le
risposte.

È **AnythingLLM 1.16.1 modificato**, non riscritto. Le modifiche sono 19, tutte
dichiarate ed elencate in [`patch/patches.js`](patch/patches.js).

---

## Cosa c'è qui dentro

```
ver02/
├── LEGGIMI.md                  questo file
├── patch/
│   ├── patches.js              LE 19 MODIFICHE: leggi prima questo
│   └── applica.js              le applica ai sorgenti di AnythingLLM
├── overlay/                    i 17 file nuovi (nessun file di AnythingLLM duplicato)
│   ├── server/utils/inabox/    configurazione, offline, percorsi, soglia, avvio
│   ├── server/scripts/         sincronizzazione, diagnostica, modelli, marchio
│   └── frontend/               tema INABOX, index.html, manifest
├── scripts/                    installazione ed esercizio (bash, macOS)
├── config/                     .env di esempio e i tre file launchd
├── docs/                       installazione, architettura, esercizio, taratura
└── app/                        generata da 00_prepara.sh — NON si modifica a mano
```

`app/` **non va mai modificata a mano**: viene ricostruita a ogni aggiornamento
e le modifiche fatte lì dentro andrebbero perse in silenzio. Tutto ciò che è
nostro sta in `overlay/` e in `patch/patches.js`.

---

## Installazione, in breve

Per la versione completa (montaggio del volume di rete, scelta del modello,
avvio automatico, firewall) vedi **[docs/INSTALLAZIONE_MAC_MINI.md](docs/INSTALLAZIONE_MAC_MINI.md)**.

```bash
./scripts/00_prepara.sh /percorso/ai/sorgenti/anything-llm   # costruisce app/
./scripts/01_installa.sh                                     # dipendenze e compilazione (~20 min)
./scripts/03_configura.sh                                    # segreti, workspace, marchio
# ora modifica app/server/.env: cartella documenti e modello
./scripts/02_scarica_modelli.sh                              # UNICO passo che usa internet
./scripts/avvia.sh
./scripts/sincronizza.sh                                     # indicizza la cartella aziendale
./scripts/verifica_offline.sh                                # controlla che non parli con nessuno
```

Poi: `http://localhost:3001` → crea l'amministratore → **Impostazioni >
Sicurezza > modalità multi-utente**.

> Finché la modalità multi-utente non è attiva, **non esporre il servizio sulla
> rete dell'ufficio**: chiunque, wi-fi ospiti compreso, leggerebbe tutti i
> documenti.

---

## Comandi di tutti i giorni

| Comando | Cosa fa |
|---|---|
| `./scripts/stato.sh` | **La prima cosa da lanciare** quando "non funziona" |
| `./scripts/avvia.sh` / `ferma.sh` | avvio e arresto manuali |
| `./scripts/sincronizza.sh` | indicizza i documenti nuovi o modificati |
| `./scripts/sincronizza.sh --simula` | mostra cosa farebbe, senza scrivere |
| `./scripts/verifica_offline.sh` | verifica l'isolamento (da rifare dopo ogni aggiornamento) |
| `./scripts/aggiorna.sh <sorgenti>` | aggiorna ad AnythingLLM più recente |
| `node patch/applica.js --elenco` | stampa le 19 modifiche con il perché di ciascuna |

Diagnostica del retrieval (il perché di una risposta sbagliata):

```bash
cd app/server && node scripts/inabox-diagnostica-retrieval.js "la domanda che ha sbagliato"
```

---

## Le cinque cose che ver02 cambia rispetto ad AnythingLLM

1. **Non parla con nessuno.** AnythingLLM, anche configurato con modelli
   locali, contatta comunque `models.dev` all'avvio, PostHog per la
   telemetria, `hub.anythingllm.com` per il Community Hub e HuggingFace per
   scaricare i modelli quando gli servono. Tutti e quattro sono spenti, e
   `verifica_offline.sh` lo dimostra.

2. **Cerca in italiano.** I modelli di default di AnythingLLM — embedding
   `all-MiniLM-L6-v2` e reranker `ms-marco-MiniLM` — sono addestrati solo su
   inglese. Sostituiti con `multilingual-e5-small` e `bge-reranker-base`.

3. **Dice "non lo so".** In AnythingLLM la soglia di rilevanza si applica alla
   similarità coseno anche in modalità rerank: il punteggio del cross-encoder
   ordina ma non esclude mai nulla, quindi su una domanda senza risposta in
   archivio l'LLM riceve comunque dei documenti e ci costruisce sopra una
   risposta plausibile e falsa. In ver02 la soglia torna al punteggio di
   rerank, come in ver01.

4. **Legge il documento intorno al chunk.** AnythingLLM passa all'LLM
   esattamente i chunk trovati. Ma la voce di listino è in un chunk e il
   "prezzi IVA esclusa" in quello dopo: ne escono risposte corrette e mutile.
   ver02 allarga ogni chunk ai suoi vicini, o passa il documento intero se è
   corto, come in ver01.

5. **Legge la cartella di rete.** AnythingLLM indicizza solo ciò che qualcuno
   trascina nella sua interfaccia, un file alla volta. `inabox-sincronizza.js`
   scorre l'albero della cartella aziendale, indicizza solo ciò che è cambiato,
   toglie ciò che è stato cancellato, e passa a ogni documento il suo percorso
   come contesto.

Il confronto riga per riga fra ver01, AnythingLLM e ver02 è nel
[README del progetto](../README.it.md#ver01-e-ver02-a-confronto).

---

## Le tre cose da NON fare

1. **Non installare Ollama in Docker su macOS.** Docker su Mac non accede alla
   GPU: lo stesso modello va da 5 a 10 volte più piano. Ollama va installato
   nativamente (`brew install ollama`).

2. **Non copiare `server/.env` da un cliente all'altro.** Contiene i segreti
   che firmano le sessioni e cifrano le chiavi nel database. `03_configura.sh`
   ne genera di nuovi su ogni macchina.

3. **Non consegnare con `INABOX_SOGLIA_RERANK` al valore di default.** Va
   misurata sui documenti reali del cliente: vedi
   [docs/TARATURA_RETRIEVAL.md](docs/TARATURA_RETRIEVAL.md). È il parametro che
   decide se il sistema dice "non lo so" o inventa, ed è l'unico che non si può
   indovinare.

---

## Licenza

AnythingLLM è distribuito da Mintplex Labs sotto licenza **MIT**, che consente
uso commerciale, modifica e ridistribuzione anche chiusa, a condizione di
conservare avviso di copyright e licenza. La copia della licenza resta in
`app/LICENSE`. Il codice di questo repository è anch'esso MIT: vedi
[../LICENSE](../LICENSE).
