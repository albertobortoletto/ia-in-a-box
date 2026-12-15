# Taratura del retrieval

**`INABOX_SOGLIA_RERANK` è l'unico parametro che non si può indovinare.**

Decide quando il sistema dice "non lo so" invece di inventare. Troppo bassa:
l'assistente risponde a tutto, anche quando non sa, e alla terza risposta
sbagliata il cliente smette di fidarsi. Troppo alta: dice "non lo so" a domande
legittime, e alla terza volta i dipendenti smettono di usarlo.

Il valore di partenza (`0.1`) è tarato sui nostri documenti di prova con
`bge-reranker-base`. **Non è universale e non va consegnato così.**

---

## Lo strumento

```bash
cd app/server
node scripts/inabox-diagnostica-retrieval.js "qual è il prezzo del quadro QE-500 per un rivenditore?"
```

Stampa, per ogni candidato: punteggio di rerank, similarità coseno, di quanti
posti il reranker l'ha spostato, il titolo e le prime righe del testo.

```
   #  rerank    coseno   movimento           documento
  ------------------------------------------------------------------
  OK  1    0.9412    0.5120   +7 (da #8)      Listini > 2026 > listino.txt
      il prezzo del quadro QE-500 per rivenditore è di ...
  OK  2    0.6180    0.6644   -1 (da #1)      Offerte > laguna_blu.pptx
      ...
  no  3    0.0140    0.5980   =               Contratti > manutenzione.txt
  no  4    0.0031    0.5511   -2 (da #2)      Verbali > riunione.docx
```

Due cose da guardare:

**La colonna `movimento`** è la dimostrazione del reranker: quanti posti ha
guadagnato il documento giusto. È anche l'unica dimostrazione che regge davanti
a chi paga.

**Il salto fra il gruppo pertinente e il resto.** Quando la risposta esiste,
c'è quasi sempre uno stacco netto (qui: 0.618 → 0.014, due ordini di
grandezza). Quando non esiste, non c'è nessuno stacco: tutti i punteggi
restano bassi e vicini.

---

## La procedura, in quattro passi

### 1. Raccogliere venti domande vere

**Non inventarle.** Vanno chieste a chi lavorerà con il sistema: al
responsabile dell'ufficio tecnico, a chi sta al telefono con i clienti, a chi
prepara i preventivi. Le domande che inventiamo noi sono sempre più facili e
più ordinate di quelle vere.

Servono due gruppi:

* **15 domande con risposta** in archivio, su documenti diversi (un listino, un
  contratto, un verbale, una procedura, un foglio Excel);
* **5 domande senza risposta**, ma plausibili e sullo stesso lessico
  aziendale — non "qual è la capitale del Perù", ma *"che sconto abbiamo fatto
  a Rossi SpA nel 2019?"* quando i documenti del 2019 non ci sono.

Il secondo gruppo è quello che conta: è lì che si misura se il sistema sa dire
"non lo so".

### 2. Misurare

```bash
cd app/server
for d in "domanda 1" "domanda 2" ...; do
  node scripts/inabox-diagnostica-retrieval.js "$d" | tee -a ../../taratura.txt
done
```

Per ognuna si annota **il punteggio del primo risultato**.

### 3. Scegliere

Si ottengono due insiemi di numeri:

```
domande CON risposta      0.94  0.88  0.91  0.62  0.77  0.85  ...   (minimo 0.62)
domande SENZA risposta    0.03  0.01  0.08  0.02  0.04            (massimo 0.08)
```

La soglia va **nel mezzo dello spazio vuoto**, più vicina al gruppo basso:

```
INABOX_SOGLIA_RERANK=0.2       # fra 0.08 e 0.62, con margine da entrambe le parti
```

**Se i due insiemi si sovrappongono**, nessuna soglia funziona e il problema è
altrove. Le cause, in ordine di frequenza:

1. **Il documento non è nell'indice.** È un `.doc`, o un PDF scansionato senza
   testo. `sincronizza.sh` li elenca: rileggere il suo output.
2. **I candidati sono troppo pochi.** Alzare `INABOX_CANDIDATI` da 30 a 50 e
   rimisurare: se il chunk giusto ora compare, era quello.
3. **I chunk sono troppo grandi.** Un chunk che mescola tre argomenti ha un
   vettore "sfocato". *Impostazioni > Preferenze splitter*: provare 700
   caratteri invece di 1000 (impone di reindicizzare).
4. **La domanda è ambigua anche per un umano.** Capita, e va detto al cliente:
   nessun sistema risponde a "quanto costa?" senza sapere cosa.

### 4. Verificare

Rimettere le 20 domande **attraverso l'interfaccia**, non con lo script, e
controllare che le 15 ricevano risposta e le 5 ricevano "Non ho trovato
informazioni…". Meglio se a farlo è la persona dell'azienda che ha fornito le
domande: vedere il sistema dire "non lo so" a una domanda impossibile è la cosa
che convince di più.

**Da rifare** ogni volta che si cambia il reranker, e alla prima aggiunta
massiccia di documenti di natura diversa (es. l'archivio tecnico dopo che
c'erano solo documenti commerciali).

---

## Gli altri parametri

| parametro | default | quando toccarlo |
|---|---|---|
| `INABOX_CANDIDATI` | 30 | alzarlo a 50 se il chunk giusto non arriva al reranker. Costa ~0,25 s ogni 10 candidati |
| `topN` (workspace) | 6 | alzarlo se le risposte sono corrette ma incomplete; costa contesto e quindi velocità |
| `INABOX_LIVELLI_PERCORSO` | 3 | alzarlo su archivi con alberi molto profondi e nomi di cartella significativi |
| `OLLAMA_MODEL_TOKEN_LIMIT` | 16384 | alzarlo solo insieme a `topN`; ogni raddoppio costa RAM per la cache delle chiavi |
| chunk size | 1000 | abbassarlo su documenti densi di numeri (listini, tabelle); **impone di reindicizzare** |

Le cartelle generiche escluse dall'intestazione (`Documenti`, `Condivisi`,
`Varie`, `Archivio`…) sono in
[`server/utils/inabox/percorso.js`](../overlay/server/utils/inabox/percorso.js).
Vanno **estese guardando l'albero del cliente**: se la sua radice si chiama
`00_ARCHIVIO_GENERALE`, quel nome va aggiunto, altrimenti compare in testa a
ogni singolo chunk diluendolo senza aggiungere nulla.

---

## Cambiare reranker

`INABOX_RERANK_MODEL` accetta qualunque modello di tipo
*sequence-classification* disponibile in formato **ONNX** per
`@xenova/transformers`.

| modello | lingue | note |
|---|---|---|
| `Xenova/bge-reranker-base` | multilingua | il default INABOX |
| `Xenova/ms-marco-MiniLM-L-6-v2` | **solo inglese** | il default di AnythingLLM: da non usare su archivi italiani |
| `mixedbread-ai/mxbai-rerank-xsmall-v1` | inglese | più lento e comunque inglese |

Il nome va verificato **prima della consegna** scaricandolo davvero:

```bash
cd app/server && node scripts/inabox-scarica-modelli.js
```

Se il modello non esiste in formato ONNX lo script lo dice subito, con la
macchina ancora connessa a internet. Su una macchina già consegnata e
scollegata, lo stesso errore arriverebbe alla prima domanda di un utente.

Dopo ogni cambio di reranker: **rifare la taratura da capo**. Reranker diversi
usano scale di punteggio diverse e non confrontabili — una soglia copiata da un
modello all'altro è un numero senza significato.
