# Esercizio e manutenzione

Cosa fare dopo la consegna: sorveglianza, guasti tipici, aggiornamenti, e
cosa dire ai dipendenti.

---

## Sorveglianza

```bash
./scripts/stato.sh
```

È la prima cosa da lanciare, sempre. Mostra in una schermata: processi,
servizi, volume di rete, spazio su disco, numero di documenti indicizzati,
stato della modalità offline e della soglia.

Il riquadro stampato **all'avvio del server** (`log/server.log`) riporta tutta
la configurazione attiva con gli avvisi:

```
==============================================================================
  INABOX  |  assistente documentale aziendale  |  configurazione attiva
==============================================================================

  RISERVATEZZA
    modalita' offline     ATTIVA   (nessuna chiamata in uscita)
    telemetria            spenta

  MODELLI
    LLM                   ollama / qwen3:8b
    embedding             native / MintplexLabs/multilingual-e5-small
    reranker              Xenova/bge-reranker-base
  ...
  ------------------------------------------------------------------------
  [!] INABOX_CARTELLA_DOCUMENTI punta a "/Volumes/Condivisi" che non esiste:
      la sincronizzazione non trovera' nulla. Il volume di rete e' montato?
==============================================================================
```

Quando il cliente telefona dicendo "non trova più niente", **quelle righe
rispondono in dieci secondi** a domande che altrimenti richiedono mezz'ora:
qualcuno ha cambiato modello? alzato la soglia? spento l'offline? il volume di
rete è caduto?

### Cosa guardare una volta al mese

| controllo | comando |
|---|---|
| lo spazio su disco non si sta esaurendo | `./scripts/stato.sh` |
| la sincronizzazione notturna gira | `tail -50 log/sincronizzazione.log` |
| il numero di documenti cresce come previsto | idem |
| nessun errore ricorrente | `grep -i error log/server.log \| tail -30` |

---

## Guasti tipici

### "Non trova un documento che esiste"

Nell'ordine:

1. **È nell'indice?** `grep "nome_del_file" log/sincronizzazione.log`
   Se compare con `[!]` o `[x]`, il motivo è scritto lì accanto.
2. **È un formato vecchio?** `.doc`, `.xls`, `.ppt` non vengono letti: vanno
   riaperti e risalvati in formato moderno. Lo script li elenca a ogni
   esecuzione.
3. **È un PDF scansionato?** Se non contiene testo, non c'è niente da
   indicizzare. Vedi "OCR" più avanti.
4. **Il retrieval sbaglia?** `node scripts/inabox-diagnostica-retrieval.js "la
   domanda"`. Se il documento giusto compare con un punteggio sotto la soglia,
   la soglia è troppo alta: vedi [TARATURA_RETRIEVAL.md](TARATURA_RETRIEVAL.md).

### "Risponde cose sbagliate / si inventa i numeri"

Quasi sempre è uno di questi tre, in quest'ordine di frequenza:

1. **La soglia è troppo bassa** e passano chunk non pertinenti. Diagnostica e
   rialzala.
2. **Lo workspace non è in modalità `query`.** Qualcuno l'ha rimesso su "chat"
   o "automatic" dalle impostazioni: in quelle modalità l'LLM può rispondere
   con la sua conoscenza generale. Ripristina con
   `node scripts/inabox-prepara-workspace.js --tutti`.
3. **Il modello è troppo piccolo** per la complessità della domanda (calcoli su
   più documenti, confronti). Vedi la tabella dei modelli in
   [INSTALLAZIONE_MAC_MINI.md](INSTALLAZIONE_MAC_MINI.md).

Se una risposta è sbagliata, **le citazioni dicono su cosa si è basata**: si
apre il documento citato e si vede subito se il problema è nel retrieval (ha
preso il documento sbagliato) o nella generazione (ha letto bene e ha
concluso male).

### "È lento"

```bash
ollama run <modello> --verbose "Una frase qualsiasi."   # eval rate: X tokens/s
```

* **Sotto 5 token/s**: il modello è troppo grande per la macchina, oppure —
  molto più probabile — Ollama sta girando in Docker e non usa la GPU.
  Verificare con `ps aux | grep ollama`: deve essere un processo nativo.
* **Prima risposta lenta, poi veloce**: normale. Il modello viene caricato in
  memoria al primo uso. Si evita tenendolo caldo:
  `launchctl` con una richiesta ogni 5 minuti, oppure
  `OLLAMA_KEEP_ALIVE=24h` nell'ambiente di Ollama.
* **Lento solo con più utenti**: Ollama serve le richieste in coda. Con più di
  3-4 utenti contemporanei serve una macchina con più banda, o `OLLAMA_NUM_PARALLEL`.

### "La sincronizzazione ha tolto tutti i documenti"

Il volume di rete non era montato quando lo script è partito: ha visto una
cartella vuota e — correttamente — ha tolto dall'indice i documenti spariti.

Rimedio immediato:

```bash
ls /Volumes/Condivisi/Documenti     # rimontare se serve
./scripts/sincronizza.sh --forza
```

Prevenzione: `autofs` invece del montaggio manuale (vedi
[INSTALLAZIONE_MAC_MINI.md](INSTALLAZIONE_MAC_MINI.md)) e la sincronizzazione
notturna pianificata **dopo** l'ora in cui il NAS completa i propri backup.

---

## PDF scansionati (OCR)

Un PDF che è solo l'immagine di una pagina non contiene testo: per INABOX è un
file vuoto, e `sincronizza.sh` lo segnala. In molte aziende è una parte
consistente dell'archivio storico.

Due strade:

1. **OCR a monte, una volta.** È quasi sempre la scelta giusta: il cliente
   ottiene PDF cercabili anche fuori da INABOX, e l'appliance resta semplice.
   Su macOS, `ocrmypdf` (`brew install ocrmypdf tesseract-lang`) su tutto
   l'archivio storico, una volta sola.
2. **OCR dentro il collector.** AnythingLLM include Tesseract:
   `TARGET_OCR_LANG=ita` in `server/.env`. Costa però decine di secondi per
   pagina sulla CPU del Mac mini, e su un archivio grande la prima
   sincronizzazione diventa impraticabile.

---

## Aggiornare AnythingLLM

```bash
./scripts/aggiorna.sh /percorso/ai/sorgenti/anything-llm-nuovo
```

Lo script:

1. **verifica a secco** che tutte le 19 modifiche INABOX si applichino ancora
   ai sorgenti nuovi, senza toccare l'installazione;
2. se anche una sola non si applica, **si ferma** e dice quale file e perché.
   Significa che a monte è cambiata proprio quella riga: va riletta e
   l'ancora va aggiornata in `patch/patches.js`. Mezz'ora di lavoro;
3. fa una copia di configurazione e database;
4. ricostruisce, reinstalla, riapplica i default INABOX e riavvia.

**Subito dopo, sempre:**

```bash
./scripts/verifica_offline.sh
```

Una versione nuova può aver introdotto una chiamata in uscita che prima non
c'era, e le nostre modifiche coprono solo quelle che conosciamo.

**Quando aggiornare.** Non a ogni versione. Ha senso quando: c'è una
correzione di sicurezza, oppure serve una funzione nuova che il cliente ha
chiesto. Un'appliance che funziona non si aggiorna per abitudine — ogni
aggiornamento è un rischio che va giustificato.

---

## Copie di sicurezza

Quello che va salvato è **`app/server/storage/`** (database, indice vettoriale,
modelli, documenti convertiti) più **`app/server/.env`** — i segreti: senza,
tutte le chiavi cifrate nel database diventano illeggibili. Gli originali dei
documenti restano sulla cartella di rete del cliente e sono già coperti dal
suo backup.

```bash
./scripts/ferma.sh
tar czf /Volumes/Backup/inabox-$(date +%Y%m%d).tar.gz \
    -C /Users/inabox/inabox/ver02/app/server storage .env
./scripts/avvia.sh
```

I modelli si possono escludere con `--exclude=storage/models` (sono ~1 GB e si
riscaricano), ma **su una macchina destinata a restare scollegata conviene
tenerli**: riscaricarli richiede di riportarla su internet.

Il database SQLite va copiato **a servizi fermi**: una copia presa a caldo può
risultare incoerente.

Senza quella copia si ricostruisce l'indice con `sincronizza.sh --forza`, ma
si perdono **utenti e cronologia delle chat**, e si spendono ore di
reindicizzazione. Vale la pena di concordare con il cliente una copia
settimanale sul suo NAS.

---

## Cosa dire ai dipendenti

Una pagina, da consegnare insieme alla macchina. Sono le tre cose che fanno la
differenza fra uno strumento usato e uno abbandonato dopo due settimane.

> **1. Fai domande specifiche.**
> "Quanto costa la manutenzione annuale del quadro QE-500?" funziona.
> "Parlami dei prezzi" no. Il sistema cerca dentro i documenti dell'azienda: più
> la domanda somiglia a come la cosa è scritta là dentro, meglio la trova.
>
> **2. Controlla sempre le fonti.**
> Sotto ogni risposta ci sono i documenti da cui è stata ricavata, ed è un link:
> si aprono. Per qualunque cosa vada in un preventivo, in un contratto o in una
> risposta a un cliente, **apri il documento e verifica**. Il sistema è molto
> bravo a trovare, non è infallibile nel riassumere.
>
> **3. "Non ho trovato informazioni" è una risposta corretta.**
> Significa che nei documenti indicizzati non c'è. Può darsi che il documento
> esista ma sia in un formato vecchio (Word 97), o che sia una scansione senza
> testo, o che stia in una cartella non sincronizzata. Segnalalo a chi gestisce
> il sistema: è un'informazione utile, non un guasto.

E una quarta, da dire a voce: *il sistema non manda niente fuori dall'azienda.
Le domande e i documenti restano sul Mac in ufficio.* È ciò che fa la
differenza fra un dipendente che ci incolla dentro un contratto e uno che non
osa.
