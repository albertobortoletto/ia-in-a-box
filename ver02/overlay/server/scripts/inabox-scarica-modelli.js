#!/usr/bin/env node
/**
 * SCARICAMENTO DEI MODELLI (l'unico programma autorizzato a usare internet)
 * ========================================================================
 * Porting di `ingestion/scarica_modelli.py` della ver01.
 *
 * AnythingLLM scarica i modelli di embedding e reranking PIGRAMENTE, al primo
 * uso. Su una macchina consegnata e scollegata dalla rete questo significa che
 * il primo utente che fa una domanda riceve un errore di rete: non all'avvio,
 * non in installazione, ma davanti al cliente.
 *
 * Questo script rovescia la cosa: si scarica tutto UNA VOLTA, in installazione,
 * con la macchina connessa. Da quel momento INABOX_OFFLINE=true impedisce
 * qualsiasi contatto con l'esterno e i modelli si caricano solo da disco.
 *
 * La cartella prodotta (server/storage/models) e' autosufficiente: si puo'
 * preparare su un'altra macchina e copiare con una chiavetta.
 *
 * Uso:  cd server && node scripts/inabox-scarica-modelli.js
 */

process.env.NODE_ENV === "development"
  ? require("dotenv").config({ path: `.env.${process.env.NODE_ENV}` })
  : require("dotenv").config();

// Questo e' l'UNICO punto in cui la modalita' offline viene disattivata, e solo
// per questo processo. Va fatto prima di caricare config/offline, perche' i
// moduli leggono la variabile al momento dell'uso.
process.env.INABOX_OFFLINE = "false";

const path = require("path");
const config = require("../utils/inabox/config");
const { modelloPresente } = require("../utils/inabox/offline");

const ok = (t) => console.log(`\x1b[32m[+]\x1b[0m ${t}`);
const info = (t) => console.log(`\x1b[90m[i]\x1b[0m ${t}`);
const errore = (t) => console.log(`\x1b[31m[x]\x1b[0m ${t}`);

async function scaricaEmbedder() {
  const { NativeEmbedder } = require("../utils/EmbeddingEngines/native");
  const embedder = new NativeEmbedder();
  info(`embedding: ${embedder.model}`);
  // Una sola frase basta: il primo uso e' cio' che innesca il download.
  const vettore = await embedder.embedTextInput("prova di scaricamento del modello");
  if (!vettore?.length) throw new Error("il modello di embedding non ha prodotto un vettore");
  ok(`embedding pronto (${vettore.length} dimensioni)`);
  return embedder.model;
}

async function scaricaReranker() {
  const { NativeEmbeddingReranker } = require("../utils/EmbeddingRerankers/native");
  const reranker = new NativeEmbeddingReranker();
  info(`reranker:  ${reranker.model}`);
  const risultato = await reranker.rerank(
    "prova",
    [{ text: "prova di scaricamento del modello" }],
    { topK: 1 }
  );
  if (!risultato?.length) throw new Error("il reranker non ha prodotto un punteggio");
  ok(`reranker pronto (punteggio di prova: ${risultato[0].rerank_score.toFixed(4)})`);
  return reranker.model;
}

async function main() {
  console.log("");
  console.log("=".repeat(78));
  console.log("  INABOX  |  scaricamento modelli  (richiede connessione a internet)");
  console.log("=".repeat(78));
  info(`destinazione: ${config.cartellaModelli()}`);
  console.log("");

  const scaricati = [];
  try {
    scaricati.push(await scaricaEmbedder());
  } catch (e) {
    errore(`embedding: ${e.message}`);
    process.exitCode = 1;
  }

  try {
    scaricati.push(await scaricaReranker());
  } catch (e) {
    errore(`reranker: ${e.message}`);
    errore(
      `Se il modello "${config.RERANK_MODEL}" non esiste in formato ONNX su ` +
        "HuggingFace, scegline un altro con INABOX_RERANK_MODEL in server/.env " +
        "(vedi docs/TARATURA_RETRIEVAL.md per le alternative verificate)."
    );
    process.exitCode = 1;
  }

  console.log("");
  console.log("-".repeat(78));
  for (const modello of scaricati) {
    const presente = modelloPresente(modello);
    console.log(
      `  ${presente ? "\x1b[32mOK\x1b[0m" : "\x1b[31mNO\x1b[0m"}  ${modello}  ` +
        `\x1b[90m${path.resolve(config.cartellaModelli(), ...modello.split("/"))}\x1b[0m`
    );
  }
  console.log("-".repeat(78));

  if (process.exitCode) {
    console.log("\n  Qualcosa non e' stato scaricato: NON scollegare la macchina dalla rete.\n");
    return;
  }

  console.log("");
  console.log("  Fatto. Da ora INABOX puo' funzionare a macchina scollegata.");
  console.log("  Verifica con:  ./scripts/verifica_offline.sh");
  console.log("");
}

main().catch((e) => {
  errore(e.message);
  console.error(e.stack);
  process.exit(1);
});
