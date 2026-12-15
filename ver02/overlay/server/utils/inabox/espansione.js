/**
 * ESPANSIONE DEL CONTESTO
 * =======================
 * Porting di `espandi_contesto()` della ver01.
 *
 * IL PROBLEMA
 * -----------
 * Il reranker sceglie i CHUNK, ma un'informazione aziendale sta quasi sempre a
 * cavallo di piu' chunk dello stesso documento: la voce del listino e' in un
 * chunk e la nota "prezzi IVA esclusa" in quello dopo; l'articolo del contratto
 * e' in un chunk e la sua deroga tre paragrafi piu' giu'.
 *
 * AnythingLLM passa all'LLM ESATTAMENTE i chunk trovati, e niente altro.
 * (`fillSourceWindow`, che sembra fare questo, in realta' recupera citazioni
 * dalle CHAT PRECEDENTI, non i pezzi vicini dello stesso documento.)
 * Il risultato sono risposte formalmente corrette ma mutile, del tipo
 * "il prezzo e' 450 EUR" senza il "a unita', per ordini sopra le 10 unita'"
 * che stava nel chunk successivo.
 *
 * LA SOLUZIONE
 * ------------
 * Il collegamento fra i chunk esiste gia' nel loro payload, senza bisogno di
 * grafi: ogni chunk sa da quale documento viene (`inabox_doc`) e in che
 * posizione (`inabox_chunk`). I vicini del chunk #3 sono il #2 e il #4 dello
 * stesso documento, e LanceDB li restituisce con un filtro, senza nessuna
 * seconda ricerca vettoriale.
 *
 *   documento corto (<= INABOX_DOCUMENTO_INTERO_MAX_CHUNK)  -> tutto intero
 *   documento lungo                                          -> trovati + vicini
 *   se si sfora INABOX_BUDGET_CONTESTO                       -> solo i trovati
 *
 * Il reranker e la soglia continuano a decidere SE rispondere e QUALI documenti
 * guardare: l'espansione decide solo QUANTO di quei documenti far leggere.
 *
 * SICUREZZA DI ESERCIZIO
 * ----------------------
 * Tutto il modulo e' avvolto in try/catch: se la lettura dei vicini fallisce
 * per qualsiasi motivo (indice creato prima di questa versione, API di LanceDB
 * cambiata in un aggiornamento, tabella in scrittura), si scrive una riga nel
 * log e si restituiscono i chunk originali. Il peggio che puo' succedere e'
 * tornare al comportamento di AnythingLLM: mai una risposta mancata.
 */

const config = require("./config");

function log(testo, ...resto) {
  console.log(`\x1b[36m[INABOX espansione]\x1b[0m ${testo}`, ...resto);
}

/**
 * AnythingLLM antepone a ogni chunk il prefisso dell'embedder e un blocco
 * <document_metadata>. Ripeterlo per ogni vicino significa sprecare contesto e
 * dare all'LLM l'impressione che siano documenti diversi: lo si tiene una
 * volta sola, in testa al testo unito.
 */
function togliIntestazione(testo) {
  if (typeof testo !== "string") return "";
  return testo
    .replace(/^(?:query|passage|search_document|search_query):\s*/i, "")
    .replace(/^<document_metadata>[\s\S]*?<\/document_metadata>\s*/i, "");
}

/**
 * Unisce due chunk consecutivi togliendo la sovrapposizione che il chunker ha
 * introdotto di proposito (chunkOverlap). Affiancandoli cosi' come sono, quel
 * pezzo di testo comparirebbe due volte: su una tabella di prezzi significa
 * far leggere all'LLM la stessa riga due volte, con il rischio che la conti due
 * volte in una somma.
 *
 * Si cerca la coda piu' lunga di `accumulato` che coincide con l'inizio di
 * `successivo`, e la si salta.
 *
 * SOGLIA_MINIMA = 12 caratteri: la sovrapposizione predefinita di AnythingLLM
 * e' 20 caratteri e puo' restringersi quando il chunker taglia su un
 * separatore, quindi 40 (la meta' di un chunk) non la troverebbe mai. Sotto i
 * 12 caratteri si comincia invece a trovare coincidenze casuali - due
 * paragrafi che finiscono e cominciano con "del contratto" - e si perderebbe
 * testo vero.
 */
const SOGLIA_MINIMA = 12;

function unisci(accumulato, successivo) {
  const massimo = Math.min(accumulato.length, successivo.length, 600);
  for (let n = massimo; n >= SOGLIA_MINIMA; n -= 1) {
    if (accumulato.endsWith(successivo.slice(0, n)))
      return accumulato + successivo.slice(n);
  }
  return `${accumulato}\n\n${successivo}`;
}

/**
 * Da {indice: testo} al testo da mettere nel prompt. I chunk consecutivi
 * vengono uniti; i salti si segnalano con [...], perche' l'LLM deve sapere che
 * li' manca un pezzo di documento e non leggere due paragrafi lontani come se
 * fossero contigui.
 */
function componi(testiPerIndice) {
  const indici = Object.keys(testiPerIndice)
    .map(Number)
    .sort((a, b) => a - b);

  const tratti = [];
  let tratto = null;
  let precedente = null;

  for (const indice of indici) {
    const testo = testiPerIndice[indice];
    if (precedente !== null && indice === precedente + 1) tratto = unisci(tratto, testo);
    else {
      if (tratto !== null) tratti.push(tratto);
      tratto = testo;
    }
    precedente = indice;
  }
  if (tratto !== null) tratti.push(tratto);

  return tratti.join("\n\n[...]\n\n");
}

/**
 * Legge da LanceDB i chunk indicati di un documento.
 * @returns {Promise<Record<number,string>>} {indice: testo}, vuoto se fallisce
 */
async function leggiChunk(tabella, idDocumento, da, a) {
  // I valori nel filtro non arrivano dall'utente (sono un uuid e due interi
  // gia' passati per Number), ma l'apostrofo si neutralizza comunque: e' la
  // differenza fra una regola rispettata sempre e una rispettata quando ci si
  // ricorda del perche'.
  const idSicuro = String(idDocumento).replace(/'/g, "''");
  const filtro = `inabox_doc = '${idSicuro}' AND inabox_chunk >= ${Number(da)} AND inabox_chunk <= ${Number(a)}`;

  const righe = await tabella
    .query()
    .where(filtro)
    .limit(a - da + 1)
    .toArray();

  const perIndice = {};
  for (const riga of righe) {
    if (typeof riga.inabox_chunk !== "number") continue;
    perIndice[riga.inabox_chunk] = riga.text;
  }
  return perIndice;
}

/**
 * Espande i testi di contesto SUL POSTO, mantenendo l'allineamento 1:1 con
 * sourceDocuments (da cui dipendono le citazioni mostrate all'utente).
 *
 * @param {object} p
 * @param {object} p.client            connessione LanceDB
 * @param {string} p.namespace         lo workspace
 * @param {string[]} p.contextTexts    modificato sul posto
 * @param {object[]} p.sourceDocuments i metadati dei chunk trovati
 */
async function espandi({ client, namespace, contextTexts, sourceDocuments }) {
  if (!config.ESPANSIONE) return contextTexts;
  if (!Array.isArray(contextTexts) || contextTexts.length === 0) return contextTexts;

  try {
    const tabella = await client.openTable(namespace);
    let budgetUsato = contextTexts.reduce((somma, t) => somma + (t?.length || 0), 0);

    // Si procede nell'ordine di rilevanza: il primo documento e' quello col
    // chunk migliore e ha la precedenza sul budget.
    for (let i = 0; i < sourceDocuments.length; i += 1) {
      const fonte = sourceDocuments[i];
      const idDocumento = fonte?.inabox_doc;
      const indice = fonte?.inabox_chunk;
      const totale = fonte?.inabox_totale;

      // Documento indicizzato prima di questa versione: niente espansione.
      // Si reindicizza con `sincronizza.sh --forza` quando si vuole.
      if (!idDocumento || typeof indice !== "number" || typeof totale !== "number")
        continue;
      if (totale <= 1) continue;

      const intero = totale <= config.DOCUMENTO_INTERO_MAX_CHUNK;
      const da = intero ? 0 : Math.max(0, indice - config.VICINI);
      const a = intero ? totale - 1 : Math.min(totale - 1, indice + config.VICINI);
      if (da === indice && a === indice) continue;

      const originale = contextTexts[i] || "";
      const perIndice = await leggiChunk(tabella, idDocumento, da, a);
      // Il chunk trovato c'e' di sicuro, anche se la lettura fallisse.
      perIndice[indice] = originale;

      // L'intestazione (prefisso embedder + <document_metadata>) si tiene una
      // volta sola: e' gia' in testa al chunk trovato.
      for (const chiave of Object.keys(perIndice)) {
        if (Number(chiave) !== indice) perIndice[chiave] = togliIntestazione(perIndice[chiave]);
      }

      const espanso = componi(perIndice);
      const costo = espanso.length - originale.length;
      if (costo <= 0) continue;

      if (budgetUsato + costo > config.BUDGET_CONTESTO) {
        // Non ci sta: si lascia il chunk com'era e si prova col successivo,
        // che potrebbe essere piu' corto. Non si esce dal ciclo.
        continue;
      }

      contextTexts[i] = espanso;
      budgetUsato += costo;
    }

    return contextTexts;
  } catch (e) {
    log(
      `non riuscita (${e.message}): si usano i soli chunk trovati. ` +
        "Il sistema risponde comunque; le risposte possono risultare piu' secche."
    );
    return contextTexts;
  }
}

module.exports = { espandi, togliIntestazione, componi, unisci };
