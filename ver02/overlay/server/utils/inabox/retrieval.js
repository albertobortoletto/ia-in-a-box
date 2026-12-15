/**
 * IL CANCELLO ANTI-ALLUCINAZIONE
 * ==============================
 * In AnythingLLM 1.16 la soglia di similarita' (`similarityThreshold`) viene
 * confrontata con la similarita' COSENO anche quando la ricerca gira in
 * modalita' "rerank":
 *
 *     // utils/vectorDbProviders/lance/index.js, rerankedSimilarityResponse()
 *     rerankResults.forEach((item) => {
 *       if (this.distanceToSimilarity(item._distance) < similarityThreshold)
 *         return;
 *       ...
 *
 * Il punteggio del cross-encoder (`item.rerank_score`), che e' l'unico che
 * distingue davvero un documento pertinente da uno che "assomiglia", viene
 * usato solo per ORDINARE, mai per ESCLUDERE. Risultato: una domanda su un
 * argomento di cui in azienda non esiste documentazione produce comunque i
 * primi N chunk per coseno, l'LLM li riceve e su quelli costruisce una risposta
 * plausibile e sbagliata.
 *
 * E' la differenza fra un assistente che dice "non lo so" e uno che inventa.
 * Per un uso aziendale non e' un dettaglio: e' il requisito.
 *
 * Questo modulo ripristina il comportamento della ver01: la soglia si applica
 * al punteggio di rerank quando c'e', al coseno quando non c'e'.
 */

const config = require("./config");

/** Contatore diagnostico, letto dallo script di diagnostica del retrieval. */
const statistiche = {
  interrogazioni: 0,
  chunkValutati: 0,
  chunkScartatiPerSoglia: 0,
  ultimoPunteggioMigliore: null,
};

/**
 * Decide se un risultato del reranker entra nel contesto dell'LLM.
 *
 * @param {object} item - il risultato di reranker.rerank(), con rerank_score
 * @param {number} similaritaCoseno - la similarita' coseno gia' calcolata
 * @param {number} sogliaCoseno - la soglia configurata nello workspace
 * @returns {boolean}
 */
function superaSoglia(item, similaritaCoseno, sogliaCoseno) {
  statistiche.chunkValutati += 1;

  const punteggioRerank = item?.rerank_score;
  const sogliaRerank = config.SOGLIA_RERANK;

  // Nessuna soglia di rerank configurata (INABOX_SOGLIA_RERANK=off):
  // comportamento originale di AnythingLLM.
  if (sogliaRerank === null || typeof punteggioRerank !== "number") {
    const passa = similaritaCoseno >= sogliaCoseno;
    if (!passa) statistiche.chunkScartatiPerSoglia += 1;
    return passa;
  }

  if (
    statistiche.ultimoPunteggioMigliore === null ||
    punteggioRerank > statistiche.ultimoPunteggioMigliore
  )
    statistiche.ultimoPunteggioMigliore = punteggioRerank;

  const passa = punteggioRerank >= sogliaRerank;
  if (!passa) statistiche.chunkScartatiPerSoglia += 1;
  return passa;
}

/**
 * Quanti candidati chiedere al bi-encoder prima del reranking.
 *
 * AnythingLLM li calcola come max(10, min(50, 10% del totale)): su un archivio
 * di 200 chunk sono 10, e se il chunk giusto per il coseno e' 15-esimo il
 * reranker non lo vede nemmeno. Il reranker puo' riordinare, non puo'
 * recuperare cio' che non ha ricevuto.
 *
 * @param {number} totaleEmbedding
 * @returns {number}
 */
function limiteCandidati(totaleEmbedding) {
  statistiche.interrogazioni += 1;
  const richiesti = config.CANDIDATI;
  // Non ha senso chiedere piu' candidati di quanti chunk esistano.
  return Math.max(1, Math.min(richiesti, Math.max(totaleEmbedding, 1)));
}

function azzeraStatistiche() {
  statistiche.interrogazioni = 0;
  statistiche.chunkValutati = 0;
  statistiche.chunkScartatiPerSoglia = 0;
  statistiche.ultimoPunteggioMigliore = null;
}

module.exports = { superaSoglia, limiteCandidati, statistiche, azzeraStatistiche };
