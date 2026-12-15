/**
 * CONFIGURAZIONE INABOX
 * =====================
 * Un solo posto da cui tutte le modifiche INABOX leggono i propri parametri.
 *
 * E' l'equivalente di `ingestion/modelli.py` della ver01: centralizza i valori
 * che in AnythingLLM sono sparsi come costanti dentro i file, cosi' che tararli
 * presso un cliente non richieda di toccare il codice (e quindi non renda piu'
 * difficile il prossimo aggiornamento di AnythingLLM).
 *
 * Precedenza, dalla piu' forte alla piu' debole:
 *   1. variabile d'ambiente gia' impostata nel processo
 *   2. valore scritto in server/.env
 *   3. default indicato qui sotto
 */

const path = require("path");

function numero(chiave, predefinito) {
  const grezzo = process.env[chiave];
  if (grezzo === undefined || grezzo === null || grezzo === "") return predefinito;
  const valore = Number(grezzo);
  return Number.isFinite(valore) ? valore : predefinito;
}

function booleano(chiave, predefinito) {
  const grezzo = process.env[chiave];
  if (grezzo === undefined || grezzo === null || grezzo === "") return predefinito;
  return ["true", "1", "si", "yes", "on"].includes(String(grezzo).toLowerCase());
}

function testo(chiave, predefinito) {
  const grezzo = process.env[chiave];
  return grezzo === undefined || grezzo === null || grezzo === "" ? predefinito : grezzo;
}

/**
 * La cartella in cui @xenova/transformers cerca (e in offline DEVE trovare)
 * i modelli di embedding e reranking gia' scaricati.
 * E' la stessa che usa AnythingLLM: storage/models.
 */
function cartellaModelli() {
  return process.env.STORAGE_DIR
    ? path.resolve(process.env.STORAGE_DIR, "models")
    : path.resolve(__dirname, "../../../storage/models");
}

const config = {
  // -------------------------------------------------------------------------
  // MODALITA' OFFLINE
  // -------------------------------------------------------------------------
  // Quando e' attiva, INABOX spegne ogni chiamata in uscita che AnythingLLM fa
  // per conto proprio: telemetria PostHog, listino prezzi da models.dev,
  // Community Hub, download di modelli da HuggingFace.
  // E' il cuore della promessa commerciale: "i vostri documenti non escono".
  // Default: ATTIVA. Va disattivata solo durante l'installazione, per scaricare
  // i modelli una volta sola (lo fa da se' lo script scarica-modelli.js).
  get OFFLINE() {
    return booleano("INABOX_OFFLINE", true);
  },

  // -------------------------------------------------------------------------
  // RETRIEVAL
  // -------------------------------------------------------------------------
  // Modello di reranking (cross-encoder). AnythingLLM usa per default
  // Xenova/ms-marco-MiniLM-L-6-v2, addestrato SOLO su inglese: su documenti
  // italiani l'ordinamento che produce e' poco piu' che casuale.
  // Il default INABOX e' un modello multilingua.
  //
  // ATTENZIONE: cambiare reranker impone di RITARARE INABOX_SOGLIA_RERANK.
  // Reranker diversi usano scale di punteggio diverse e non confrontabili.
  get RERANK_MODEL() {
    return testo("INABOX_RERANK_MODEL", "Xenova/bge-reranker-base");
  },

  // Quanti candidati il bi-encoder consegna al reranker.
  // AnythingLLM li calcola come max(10, min(50, 10% degli embedding)): su un
  // archivio piccolo (200 chunk) sono 10, troppo pochi perche' il reranker
  // possa recuperare il chunk giusto se il coseno lo ha messo 15-esimo.
  // Il reranker puo' riordinare, non puo' recuperare cio' che non ha ricevuto.
  get CANDIDATI() {
    return numero("INABOX_CANDIDATI", 30);
  },

  // Soglia sul punteggio del RERANKER (non del coseno) sotto la quale un chunk
  // viene scartato. E' il cancello anti-allucinazione della ver01.
  // null = disattivata (si torna al comportamento originale di AnythingLLM).
  //
  // Il valore va MISURATO sui documenti reali del cliente con
  // `node server/scripts/inabox-diagnostica-retrieval.js`. Quello indicato qui
  // e' tarato su bge-reranker-base e va considerato un punto di partenza.
  get SOGLIA_RERANK() {
    const grezzo = process.env.INABOX_SOGLIA_RERANK;
    if (grezzo === undefined || grezzo === "" || String(grezzo).toLowerCase() === "off")
      return null;
    const valore = Number(grezzo);
    return Number.isFinite(valore) ? valore : 0.1;
  },

  // -------------------------------------------------------------------------
  // ESPANSIONE DEL CONTESTO (vedi utils/inabox/espansione.js)
  // -------------------------------------------------------------------------
  // Il reranker trova i chunk; all'LLM si passano anche quelli intorno, perche'
  // un'informazione aziendale sta quasi sempre a cavallo di piu' chunk.
  // false = comportamento di AnythingLLM (solo i chunk trovati).
  get ESPANSIONE() {
    return booleano("INABOX_ESPANSIONE", true);
  },

  // Documenti con al massimo questo numero di chunk vengono passati INTERI:
  // un CV, un verbale, una procedura, un listino breve.
  get DOCUMENTO_INTERO_MAX_CHUNK() {
    return numero("INABOX_DOCUMENTO_INTERO_MAX_CHUNK", 6);
  },

  // Nei documenti piu' lunghi: quanti chunk aggiungere prima e dopo ogni chunk
  // trovato (1 = il precedente e il successivo).
  get VICINI() {
    return numero("INABOX_VICINI", 1);
  },

  // Tetto al testo dei documenti nel prompt, in caratteri. Deve stare nella
  // finestra di contesto dell'LLM insieme a istruzioni, domanda e risposta:
  //   16384 token - 1000 di risposta - ~400 di istruzioni -> ~15000 liberi
  //   24000 caratteri di italiano sono ~7000-8000 token: margine ampio.
  // Se si alza OLLAMA_MODEL_TOKEN_LIMIT si puo' alzare anche questo.
  get BUDGET_CONTESTO() {
    return numero("INABOX_BUDGET_CONTESTO", 24000);
  },

  // -------------------------------------------------------------------------
  // CONTESTO DEL CHUNK (intestazione di percorso)
  // -------------------------------------------------------------------------
  // Quanti livelli di cartella tenere nell'intestazione di ogni chunk, i piu'
  // vicini al file (che sono i piu' specifici).
  get LIVELLI_PERCORSO() {
    return numero("INABOX_LIVELLI_PERCORSO", 3);
  },

  // -------------------------------------------------------------------------
  // SINCRONIZZAZIONE DELLA CARTELLA AZIENDALE
  // -------------------------------------------------------------------------
  // La radice dei documenti da indicizzare, letta RICORSIVAMENTE.
  // Presso un cliente e' la sua cartella di rete gia' montata, es.
  //   INABOX_CARTELLA_DOCUMENTI=/Volumes/Condivisi/Documenti
  get CARTELLA_DOCUMENTI() {
    return testo("INABOX_CARTELLA_DOCUMENTI", null);
  },

  // Lo workspace (slug) in cui riversare i documenti della cartella.
  get WORKSPACE_SINCRONIZZATO() {
    return testo("INABOX_WORKSPACE", "archivio");
  },

  // Tetto alla dimensione di un singolo file da leggere, in MB. Oltre questa
  // soglia il file viene saltato con un avviso: un PDF da 400 MB blocca il
  // collector per minuti e quasi sempre e' una scansione senza testo.
  get MAX_MB_FILE() {
    return numero("INABOX_MAX_MB_FILE", 50);
  },

  // -------------------------------------------------------------------------
  // PERCORSI
  // -------------------------------------------------------------------------
  cartellaModelli,

  // Stato della sincronizzazione (quali file, con quale data e dimensione,
  // sono gia' stati indicizzati). E' l'equivalente degli ID deterministici
  // di ver01: serve a non reindicizzare cio' che non e' cambiato.
  get STATO_SINCRONIZZAZIONE() {
    return process.env.STORAGE_DIR
      ? path.resolve(process.env.STORAGE_DIR, "inabox-sync.json")
      : path.resolve(__dirname, "../../../storage/inabox-sync.json");
  },
};

module.exports = config;
