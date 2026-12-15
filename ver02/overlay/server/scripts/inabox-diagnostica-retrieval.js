#!/usr/bin/env node
/**
 * DIAGNOSTICA DEL RETRIEVAL (senza LLM)
 * =====================================
 * Porting di `ingestion/search.py` della ver01.
 *
 * Mostra i due stadi della ricerca separatamente:
 *
 *   Stadio 1 - BI-ENCODER (veloce, impreciso)
 *       la domanda diventa un vettore, LanceDB restituisce i N candidati piu'
 *       vicini per coseno. Costo: 1 forward pass + una ricerca su indice.
 *
 *   Stadio 2 - CROSS-ENCODER (lento, preciso)
 *       ogni candidato viene riletto INSIEME alla domanda e riceve un nuovo
 *       punteggio. Costo: 1 forward pass per candidato.
 *
 * Serve a due cose, entrambe pratiche:
 *
 *   1. TARARE INABOX_SOGLIA_RERANK sui documenti reali del cliente.
 *      Il valore di default e' tarato sui nostri documenti di prova e NON e'
 *      universale. Si fanno 15-20 domande vere (di cui 5 senza risposta in
 *      archivio) e si guarda dove cade la separazione.
 *
 *   2. Spiegare al cliente perche' il reranker serve. La colonna "movimento"
 *      mostra quanti posti ha guadagnato il documento giusto: e' l'unica
 *      dimostrazione che regge davanti a chi paga.
 *
 * Uso:
 *     cd server && node scripts/inabox-diagnostica-retrieval.js "qual e' il prezzo del quadro QE-500?"
 *     cd server && node scripts/inabox-diagnostica-retrieval.js --workspace archivio "..."
 */

process.env.NODE_ENV === "development"
  ? require("dotenv").config({ path: `.env.${process.env.NODE_ENV}` })
  : require("dotenv").config();

const config = require("../utils/inabox/config");

const COLORI = {
  verde: "\x1b[32m", giallo: "\x1b[33m", rosso: "\x1b[31m",
  grigio: "\x1b[90m", ciano: "\x1b[36m", fine: "\x1b[0m",
};

function taglia(testo, lunghezza) {
  const pulito = String(testo).replace(/\s+/g, " ").trim();
  return pulito.length > lunghezza ? `${pulito.slice(0, lunghezza)}...` : pulito;
}

async function main() {
  const argomenti = process.argv.slice(2);
  let slug = config.WORKSPACE_SINCRONIZZATO;

  const indiceWorkspace = argomenti.indexOf("--workspace");
  if (indiceWorkspace !== -1) {
    slug = argomenti[indiceWorkspace + 1];
    argomenti.splice(indiceWorkspace, 2);
  }

  const domanda = argomenti.join(" ").trim();
  if (!domanda) {
    console.log('Uso: node scripts/inabox-diagnostica-retrieval.js "la tua domanda"');
    process.exit(1);
  }

  const { getVectorDbClass, getEmbeddingEngineSelection } = require("../utils/helpers");
  const { NativeEmbeddingReranker } = require("../utils/EmbeddingRerankers/native");
  const { Workspace } = require("../models/workspace");

  const workspace = await Workspace.get({ slug });
  if (!workspace) {
    console.error(`Lo workspace "${slug}" non esiste.`);
    process.exit(1);
  }

  const VectorDb = getVectorDbClass();
  const totale = await VectorDb.namespaceCount(slug);
  if (!totale) {
    console.error(`Lo workspace "${slug}" non contiene chunk indicizzati.`);
    console.error("Esegui prima: node scripts/inabox-sincronizza.js");
    process.exit(1);
  }

  const embedder = getEmbeddingEngineSelection();
  const { client } = await VectorDb.connect();
  const tabella = await client.openTable(slug);

  // --- STADIO 1 ------------------------------------------------------------
  const inizioEmbedding = Date.now();
  const vettore = await embedder.embedTextInput(domanda);
  const msEmbedding = Date.now() - inizioEmbedding;

  const limite = Math.min(config.CANDIDATI, totale);
  const inizioRicerca = Date.now();
  const candidati = await tabella
    .vectorSearch(vettore)
    .distanceType("cosine")
    .limit(limite)
    .toArray();
  const msRicerca = Date.now() - inizioRicerca;

  // Posizione assegnata dal bi-encoder, per mostrare come cambia la classifica.
  const posizioneBi = new Map();
  candidati.forEach((item, indice) => posizioneBi.set(item.id, indice + 1));

  // --- STADIO 2 ------------------------------------------------------------
  const reranker = new NativeEmbeddingReranker();
  const inizioRerank = Date.now();
  const riordinati = await reranker.rerank(domanda, candidati, { topK: limite });
  const msRerank = Date.now() - inizioRerank;

  // --- OUTPUT --------------------------------------------------------------
  const soglia = config.SOGLIA_RERANK;

  console.log("");
  console.log("=".repeat(96));
  console.log(`  DOMANDA: ${domanda}`);
  console.log("=".repeat(96));
  console.log(
    `  workspace: ${slug} (${totale} chunk)   embedding: ${embedder.model || embedder.className}`
  );
  console.log(`  reranker:  ${config.RERANK_MODEL}`);
  console.log(
    `  tempi:     embedding ${msEmbedding}ms   ricerca ${msRicerca}ms   rerank ${msRerank}ms` +
      `   ${COLORI.grigio}(totale ${msEmbedding + msRicerca + msRerank}ms)${COLORI.fine}`
  );
  console.log(
    `  soglia:    ${soglia === null ? "DISATTIVATA" : soglia}   candidati: ${limite}   topN: ${workspace.topN || 4}`
  );
  console.log("-".repeat(96));
  console.log("");
  console.log("   #  rerank    coseno   movimento      documento");
  console.log("  " + "-".repeat(92));

  const passati = [];
  riordinati.forEach((item, indice) => {
    const nuova = indice + 1;
    const vecchia = posizioneBi.get(item.id) ?? nuova;
    const rerank = typeof item.rerank_score === "number" ? item.rerank_score : null;
    const coseno = VectorDb.distanceToSimilarity(item._distance);

    let movimento;
    if (vecchia === nuova) movimento = "=";
    else if (vecchia > nuova) movimento = `${COLORI.verde}+${vecchia - nuova} (da #${vecchia})${COLORI.fine}`;
    else movimento = `${COLORI.grigio}-${nuova - vecchia} (da #${vecchia})${COLORI.fine}`;

    const passa = soglia === null || (rerank !== null && rerank >= soglia);
    if (passa) passati.push(item);

    const segno = passa ? `${COLORI.verde}OK${COLORI.fine}` : `${COLORI.rosso}no${COLORI.fine}`;
    const titolo = item.title || item.docpath || "(senza titolo)";

    console.log(
      `  ${segno} ${String(nuova).padStart(2)}  ` +
        `${(rerank === null ? "  n/d" : rerank.toFixed(4)).padStart(8)}  ` +
        `${coseno.toFixed(4).padStart(7)}   ${movimento.padEnd(32)}  ${taglia(titolo, 40)}`
    );
    if (nuova <= 5) console.log(`      ${COLORI.grigio}${taglia(item.text, 88)}${COLORI.fine}`);
  });

  console.log("");
  console.log("-".repeat(96));
  if (soglia !== null) {
    if (passati.length === 0) {
      console.log(
        `  ${COLORI.giallo}Nessun chunk supera la soglia ${soglia}.${COLORI.fine}\n` +
          "  In esercizio l'LLM NON viene interrogato e la risposta e':\n" +
          `  "${require("../utils/inabox/workspace").RIFIUTO}"\n` +
          `  (miglior punteggio ottenuto: ${(riordinati[0]?.rerank_score ?? 0).toFixed(4)})`
      );
    } else {
      console.log(
        `  ${passati.length} chunk su ${riordinati.length} superano la soglia ${soglia}; ` +
          `i primi ${workspace.topN || 4} finiscono nel prompt.`
      );
    }
  } else {
    console.log(
      `  ${COLORI.giallo}INABOX_SOGLIA_RERANK non e' impostata:${COLORI.fine} tutti i chunk ` +
        "passano e l'LLM ricevera' comunque qualcosa, anche su domande senza risposta."
    );
  }

  // Il consiglio di taratura: fra il punteggio migliore e il secondo c'e'
  // quasi sempre un salto netto quando la risposta esiste, e nessun salto
  // quando non esiste. E' li' che va messa la soglia.
  const punteggi = riordinati
    .map((i) => i.rerank_score)
    .filter((p) => typeof p === "number");
  if (punteggi.length >= 2) {
    console.log(
      `  ${COLORI.ciano}taratura:${COLORI.fine} migliore ${punteggi[0].toFixed(4)}, ` +
        `secondo ${punteggi[1].toFixed(4)}, peggiore ${punteggi[punteggi.length - 1].toFixed(4)}`
    );
  }
  console.log("");
}

main()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(`\x1b[31m[x]\x1b[0m ${e.message}`);
    console.error(e.stack);
    process.exit(1);
  });
