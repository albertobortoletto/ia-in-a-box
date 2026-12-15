/**
 * IL RIQUADRO DI AVVIO
 * ====================
 * Porting di `stampa_configurazione()` della ver01.
 *
 * Serve a diagnosticare: quando dal cliente "il sistema non trova piu' niente",
 * questo blocco nei log dice subito se qualcuno ha cambiato modello, alzato la
 * soglia, spento la modalita' offline o puntato a uno workspace sbagliato.
 * Senza, si indovina - al telefono, con il cliente che aspetta.
 *
 * AnythingLLM all'avvio stampa una ventina di righe non correlate fra loro e
 * nessun riepilogo. Questo e' il riepilogo.
 */

const config = require("./config");
const { modelloPresente } = require("./offline");

const LARGHEZZA = 78;

function riga(etichetta, valore, nota = "") {
  const testo = `  ${String(etichetta).padEnd(24)}${valore}`;
  console.log(nota ? `${testo}   ${nota}` : testo);
}

async function stampaRiquadro() {
  const avvisi = [];

  console.log("\n" + "=".repeat(LARGHEZZA));
  console.log("  INABOX  |  assistente documentale aziendale  |  configurazione attiva");
  console.log("=".repeat(LARGHEZZA));

  // --- riservatezza -------------------------------------------------------
  console.log("\n  RISERVATEZZA");
  riga(
    "  modalita' offline",
    config.OFFLINE ? "ATTIVA" : "DISATTIVATA",
    config.OFFLINE
      ? "(nessuna chiamata in uscita)"
      : "<- il sistema puo' contattare internet"
  );
  if (!config.OFFLINE)
    avvisi.push(
      "INABOX_OFFLINE non e' attiva: telemetria, listino prezzi e download " +
        "modelli sono di nuovo abilitati. Va riattivata prima della consegna."
    );
  riga(
    "  telemetria",
    process.env.DISABLE_TELEMETRY === "true" || config.OFFLINE ? "spenta" : "ACCESA"
  );

  // --- modelli ------------------------------------------------------------
  console.log("\n  MODELLI");
  const provider = process.env.LLM_PROVIDER || "(non configurato)";
  const modelloLlm =
    process.env.OLLAMA_MODEL_PREF ||
    process.env.OMLX_LLM_MODEL_PREF ||
    process.env.LMSTUDIO_MODEL_PREF ||
    process.env.GENERIC_OPEN_AI_MODEL_PREF ||
    "(non impostato)";
  riga("  LLM", `${provider} / ${modelloLlm}`);

  const PROVIDER_LOCALI = ["ollama", "omlx", "lmstudio", "localai", "koboldcpp", "textgenwebui"];
  if (!PROVIDER_LOCALI.includes(provider) && provider !== "generic-openai")
    avvisi.push(
      `LLM_PROVIDER="${provider}" non e' un motore locale: le domande e i ` +
        "documenti citati uscirebbero dalla rete aziendale."
    );

  const embedder = process.env.EMBEDDING_ENGINE || "native";
  const modelloEmbedding =
    process.env.EMBEDDING_MODEL_PREF || "MintplexLabs/multilingual-e5-small";
  riga("  embedding", `${embedder} / ${modelloEmbedding}`);
  if (embedder === "native" && modelloEmbedding.includes("all-MiniLM"))
    avvisi.push(
      "il modello di embedding e' all-MiniLM-L6-v2, addestrato solo su " +
        "inglese: su documenti italiani la ricerca perde molta precisione. " +
        "Usare MintplexLabs/multilingual-e5-small."
    );

  const reranker = config.RERANK_MODEL;
  const rerankerOk = modelloPresente(reranker);
  riga("  reranker", reranker, rerankerOk ? "" : "<- NON PRESENTE SU DISCO");
  if (!rerankerOk && config.OFFLINE)
    avvisi.push(
      `il reranker ${reranker} non e' su disco e la modalita' offline ne ` +
        "impedisce il download: la modalita' rerank fallira'. " +
        "Eseguire ./scripts/02_scarica_modelli.sh"
    );
  if (reranker.includes("ms-marco"))
    avvisi.push(
      "il reranker ms-marco-MiniLM e' addestrato solo su inglese: su " +
        "documenti italiani l'ordinamento che produce e' quasi casuale."
    );
  riga("  cartella modelli", config.cartellaModelli());

  // --- retrieval ----------------------------------------------------------
  console.log("\n  RETRIEVAL");
  riga("  candidati al rerank", String(config.CANDIDATI));
  const soglia = config.SOGLIA_RERANK;
  riga(
    "  soglia rerank",
    soglia === null ? "DISATTIVATA" : String(soglia),
    soglia === null ? "<- difesa anti-allucinazione spenta" : ""
  );
  if (soglia === null)
    avvisi.push(
      "INABOX_SOGLIA_RERANK e' spenta: l'LLM ricevera' comunque i primi " +
        "chunk per coseno anche quando nessuno e' pertinente."
    );
  if (soglia !== null && soglia > 0.5)
    avvisi.push(
      `soglia rerank ${soglia} molto alta: rischio di non rispondere a ` +
        "domande legittime. Va misurata, non indovinata."
    );
  riga("  livelli di percorso", String(config.LIVELLI_PERCORSO));

  // --- documenti ----------------------------------------------------------
  console.log("\n  DOCUMENTI");
  const cartella = config.CARTELLA_DOCUMENTI;
  if (cartella) {
    const fs = require("fs");
    const esiste = fs.existsSync(cartella);
    riga("  cartella aziendale", cartella, esiste ? "(sottocartelle comprese)" : "<- ASSENTE");
    if (!esiste)
      avvisi.push(
        `INABOX_CARTELLA_DOCUMENTI punta a "${cartella}" che non esiste: ` +
          "la sincronizzazione non trovera' nulla. Il volume di rete e' montato?"
      );
    riga("  workspace", config.WORKSPACE_SINCRONIZZATO);
  } else {
    riga("  cartella aziendale", "non configurata", "(solo caricamento manuale)");
  }

  // --- dati ---------------------------------------------------------------
  // STORAGE_DIR deve essere <app>/server/storage. Se qualcuno lo sposta,
  // il database (il cui percorso e' scritto in prisma/schema.prisma) e la
  // cartella di scambio del collector restano indietro, e il guasto si
  // manifesta molto dopo, come un caricamento documenti che fallisce.
  const path = require("path");
  const attesa = path.resolve(__dirname, "../../storage");
  const impostata = process.env.STORAGE_DIR
    ? path.resolve(process.env.STORAGE_DIR)
    : null;
  if (impostata && impostata !== attesa)
    avvisi.push(
      `STORAGE_DIR punta a "${impostata}" invece che a "${attesa}": il ` +
        "database e la cartella di scambio del collector restano altrove. " +
        "Per usare un altro disco serve un collegamento simbolico."
    );

  // --- rete ---------------------------------------------------------------
  console.log("\n  RETE");
  const porta = process.env.SERVER_PORT || 3001;
  riga("  porta", String(porta));
  const multiUtente = await statoMultiUtente();
  riga(
    "  modalita' multi-utente",
    multiUtente === null ? "?" : multiUtente ? "attiva" : "NON ATTIVA",
    multiUtente ? "" : "<- nessun controllo per utente"
  );
  if (multiUtente === false)
    avvisi.push(
      "la modalita' multi-utente non e' attiva: non c'e' distinzione fra " +
        "utenti ne' tracciabilita' di chi ha letto cosa. Va attivata prima " +
        "di esporre il servizio sulla rete dell'ufficio."
    );

  if (avvisi.length) {
    console.log("\n  " + "-".repeat(LARGHEZZA - 4));
    for (const avviso of avvisi) console.log(`  [!] ${avviso}`);
  }

  console.log("\n" + "=".repeat(LARGHEZZA) + "\n");
}

async function statoMultiUtente() {
  try {
    const { SystemSettings } = require("../../models/systemSettings");
    return await SystemSettings.isMultiUserMode();
  } catch {
    return null;
  }
}

module.exports = { stampaRiquadro };
