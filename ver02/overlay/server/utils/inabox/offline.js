/**
 * BLOCCO DELLE USCITE DI RETE
 * ===========================
 * AnythingLLM, anche configurato con LLM ed embedder locali, contatta comunque
 * internet per conto proprio in almeno quattro punti:
 *
 *   1. telemetria PostHog             (models/telemetry.js)
 *   2. listino prezzi models.dev      (utils/helpers/modelPricing) - all'avvio
 *   3. Community Hub                  (models/communityHub.js)
 *   4. download modelli da HuggingFace (@xenova/transformers) - al primo uso
 *
 * I primi tre sono spenti dalle patch INABOX. Il quarto e' legittimo durante
 * l'installazione e inaccettabile dopo: se il modello non e' gia' su disco,
 * la libreria va a cercarlo online e su una macchina isolata fallisce con un
 * errore di rete incomprensibile, a meta' di una domanda dell'utente.
 *
 * Questo modulo rende quel fallimento ESPLICITO e ANTICIPATO, esattamente come
 * fa `percorso_modello()` in ver01: meglio fermarsi all'avvio con un messaggio
 * che dice cosa fare, che sbagliare in silenzio davanti al cliente.
 */

const fs = require("fs");
const path = require("path");
const config = require("./config");

function log(testo, ...resto) {
  console.log(`\x1b[36m[INABOX]\x1b[0m ${testo}`, ...resto);
}

/**
 * Configura l'ambiente di @xenova/transformers.
 *
 * In modalita' offline: i modelli si caricano SOLO da disco. Nessun tentativo
 * di risoluzione su huggingface.co ne' sul CDN di Mintplex Labs.
 *
 * @param {object} env - l'oggetto `env` esportato da @xenova/transformers
 * @param {string} cacheDir - la cartella dei modelli gia' scaricati
 */
function bloccaTransformers(env, cacheDir = config.cartellaModelli()) {
  if (!config.OFFLINE) {
    log("Modalita' offline DISATTIVATA: i modelli mancanti verranno scaricati.");
    return env;
  }

  env.allowRemoteModels = false;
  env.allowLocalModels = true;
  env.localModelPath = cacheDir;
  env.cacheDir = cacheDir;
  return env;
}

/**
 * Verifica che un modello sia davvero presente su disco, e si ferma con
 * istruzioni se non lo e'.
 *
 * @param {string} nomeModello - es. "Xenova/bge-reranker-base"
 * @param {string} cacheDir
 * @returns {boolean} true se presente
 */
function modelloPresente(nomeModello, cacheDir = config.cartellaModelli()) {
  const cartella = path.resolve(cacheDir, ...nomeModello.split("/"));
  if (!fs.existsSync(cartella)) return false;
  // Un .onnx e' il file che serve davvero: una cartella con il solo
  // config.json e' il residuo di un download interrotto.
  const contenuto = [];
  const visita = (dir, profondita = 0) => {
    if (profondita > 3) return;
    for (const voce of fs.readdirSync(dir, { withFileTypes: true })) {
      if (voce.isDirectory()) visita(path.resolve(dir, voce.name), profondita + 1);
      else contenuto.push(voce.name);
    }
  };
  try {
    visita(cartella);
  } catch {
    return false;
  }
  return contenuto.some((nome) => nome.endsWith(".onnx"));
}

/**
 * Messaggio d'errore leggibile per un modello mancante in modalita' offline.
 */
function erroreModelloMancante(nomeModello, cacheDir = config.cartellaModelli()) {
  return [
    "",
    `[!] Modello non presente in locale: ${nomeModello}`,
    `    Cercato in: ${path.resolve(cacheDir, ...nomeModello.split("/"))}`,
    "",
    "    INABOX e' in modalita' offline e non scarica nulla da internet.",
    "    Va scaricato una volta, con la macchina connessa:",
    "",
    "      ./scripts/02_scarica_modelli.sh",
    "",
    "    La cartella dei modelli si puo' anche preparare su un'altra macchina",
    "    e copiare con una chiavetta: e' autosufficiente.",
    "",
  ].join("\n");
}

/**
 * Controllo all'avvio: stampa lo stato dei modelli locali e avvisa se qualcosa
 * manca, PRIMA che un utente faccia la prima domanda.
 */
function verificaModelliAllAvvio(modelli = []) {
  if (!config.OFFLINE) return true;
  const mancanti = modelli.filter((m) => !modelloPresente(m));
  if (mancanti.length === 0) {
    log(`Modalita' offline attiva. Modelli locali verificati: ${modelli.join(", ")}`);
    return true;
  }
  for (const modello of mancanti) console.error(erroreModelloMancante(modello));
  return false;
}

module.exports = {
  bloccaTransformers,
  modelloPresente,
  erroreModelloMancante,
  verificaModelliAllAvvio,
  log,
};
