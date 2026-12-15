/**
 * LE MODIFICHE INABOX AI FILE DI ANYTHINGLLM
 * ==========================================
 * Ogni modifica e' dichiarata qui: file, motivo, testo esatto da sostituire,
 * testo nuovo. Non ci sono diff binari ne' file sorgenti duplicati.
 *
 * PERCHE' COSI' E NON UN FORK COPIATO
 * -----------------------------------
 * AnythingLLM e' un progetto di alcune migliaia di file, in sviluppo attivo.
 * Un fork copiato e' leggibile il primo giorno e ingestibile al terzo
 * aggiornamento: nessuno sa piu' quali righe sono nostre. Con questo elenco:
 *
 *   - si vede a colpo d'occhio tutto cio' che INABOX cambia (19 modifiche);
 *   - se un aggiornamento di AnythingLLM tocca una riga che noi modifichiamo,
 *     l'ancora non combacia e l'installazione SI FERMA con un messaggio che
 *     dice quale file e perche'. Non si scopre il problema in produzione;
 *   - la revisione del codice da parte del cliente (o di un suo consulente)
 *     dura mezz'ora invece di una settimana.
 *
 * REGOLE PER CHI AGGIUNGE UNA MODIFICA
 *   - `cerca` deve comparire UNA SOLA VOLTA nel file: se e' ambiguo, allargalo.
 *   - `sostituisci` deve contenere `cerca` per intero quando si tratta di un
 *     inserimento, cosi' la modifica resta leggibile.
 *   - ogni modifica ha un `perche'` scritto per chi non c'era.
 */

module.exports = [
  // =========================================================================
  // 1-5. RISERVATEZZA: chiudere le uscite di rete
  // =========================================================================
  {
    id: "offline-prezzi-modelli",
    file: "server/utils/helpers/modelPricing/index.js",
    perche:
      "All'avvio AnythingLLM scarica il listino prezzi dei modelli cloud da " +
      "models.dev. Su un'appliance aziendale e' una chiamata in uscita che " +
      "non serve a nulla (l'LLM e' locale e non costa niente a token) e che " +
      "contraddice esattamente cio' che vendiamo.",
    cerca: `  async #refresh() {
    try {
      const headers = {};`,
    sostituisci: `  async #refresh() {
    // [INABOX] In un'installazione isolata non si contatta models.dev.
    if (require("../../inabox/config").OFFLINE) {
      log("[INABOX] modalita' offline: nessun aggiornamento prezzi da models.dev.");
      return;
    }
    try {
      const headers = {};`,
  },

  {
    id: "offline-telemetria",
    file: "server/models/telemetry.js",
    perche:
      "La telemetria PostHog e' attiva per default e si spegne con " +
      "DISABLE_TELEMETRY=true, cioe' con una variabile che chiunque puo' " +
      "togliere dal .env senza accorgersene. Qui la modalita' offline la " +
      "spegne in modo che per riaccenderla si debba dichiararlo.",
    cerca: `  client: function () {
    if (process.env.DISABLE_TELEMETRY === "true" || this.isDev()) return null;`,
    sostituisci: `  client: function () {
    // [INABOX] La modalita' offline ha la precedenza su qualsiasi altra
    // impostazione: nessun evento lascia la macchina.
    if (require("../utils/inabox/config").OFFLINE) return null;
    if (process.env.DISABLE_TELEMETRY === "true" || this.isDev()) return null;`,
  },

  {
    id: "offline-community-hub",
    file: "server/endpoints/communityHub.js",
    perche:
      "Il Community Hub scarica prompt e agent skill da hub.anythingllm.com. " +
      "In un'appliance aziendale e' sia un'uscita di rete sia una via per " +
      "introdurre istruzioni non riviste nel sistema che legge i documenti " +
      "riservati. Si spegne insieme all'intero gruppo di rotte.",
    cerca: `function communityHubEndpoints(app) {
  if (!app) return;`,
    sostituisci: `function communityHubEndpoints(app) {
  if (!app) return;
  // [INABOX] In modalita' offline le rotte del Community Hub non vengono
  // nemmeno registrate: rispondono 404 come qualsiasi indirizzo inesistente.
  if (require("../utils/inabox/config").OFFLINE) {
    console.log(
      "\\x1b[36m[INABOX]\\x1b[0m Community Hub disattivato (modalita' offline)."
    );
    return;
  }`,
  },

  {
    id: "offline-transformers-embedder",
    file: "server/utils/EmbeddingEngines/native/index.js",
    perche:
      "@xenova/transformers, se non trova un modello su disco, lo cerca su " +
      "huggingface.co e poi sul CDN di Mintplex Labs. Su una macchina isolata " +
      "quel tentativo fallisce a meta' della domanda di un utente, con un " +
      "errore di rete illeggibile. In offline si carica SOLO da disco.",
    cerca: `        import("@xenova/transformers").then(({ pipeline, env }) => {
          if (!this.modelDownloaded) {`,
    sostituisci: `        import("@xenova/transformers").then(({ pipeline, env }) => {
          require("../../inabox/offline").bloccaTransformers(env, this.cacheDir);
          if (!this.modelDownloaded) {`,
  },

  {
    id: "offline-transformers-reranker",
    file: "server/utils/EmbeddingRerankers/native/index.js",
    perche: "Stesso motivo del punto precedente, per il modello di reranking.",
    cerca: `        const { AutoModelForSequenceClassification, AutoTokenizer, env } =
          await import("@xenova/transformers");
        this.log(\`Loading reranker suite...\`);`,
    sostituisci: `        const { AutoModelForSequenceClassification, AutoTokenizer, env } =
          await import("@xenova/transformers");
        require("../../inabox/offline").bloccaTransformers(env, this.cacheDir);
        this.log(\`Loading reranker suite...\`);`,
  },

  // =========================================================================
  // 6-7. LINGUA: i modelli di default di AnythingLLM sono solo inglesi
  // =========================================================================
  {
    id: "embedding-multilingua",
    file: "server/utils/EmbeddingEngines/native/index.js",
    perche:
      "Il default di AnythingLLM e' all-MiniLM-L6-v2, addestrato solo su " +
      "inglese. Su un archivio italiano la ricerca perde molta precisione, e " +
      "il sintomo (\"a volte non trova\") non porta nessuno a sospettare del " +
      "modello. multilingual-e5-small e' lo stesso modello della ver01 ed e' " +
      "gia' fra quelli supportati: cambia solo quale si sceglie da soli.",
    cerca: `  static defaultModel = "Xenova/all-MiniLM-L6-v2";`,
    sostituisci: `  // [INABOX] Default multilingua: vedi il commento in patch/patches.js.
  static defaultModel = "MintplexLabs/multilingual-e5-small";`,
  },

  {
    id: "reranker-multilingua",
    file: "server/utils/EmbeddingRerankers/native/index.js",
    perche:
      "Il reranker di AnythingLLM (Xenova/ms-marco-MiniLM-L-6-v2) e' " +
      "addestrato su MS MARCO, che e' in inglese. Su coppie (domanda " +
      "italiana, chunk italiano) i punteggi che produce sono quasi casuali: " +
      "il secondo stadio della ricerca, cioe' l'unico che distingue davvero " +
      "il documento giusto, di fatto non funziona. Qui il modello diventa " +
      "configurabile e il default e' multilingua.",
    cerca: `    this.model = "Xenova/ms-marco-MiniLM-L-6-v2";`,
    sostituisci: `    // [INABOX] Reranker configurabile e multilingua per default.
    // Cambiarlo IMPONE di ritarare INABOX_SOGLIA_RERANK: reranker diversi
    // usano scale di punteggio diverse e non confrontabili.
    this.model = require("../../inabox/config").RERANK_MODEL;`,
  },

  // =========================================================================
  // 8-12. RETRIEVAL: il cancello anti-allucinazione
  // =========================================================================
  {
    id: "lance-import-inabox",
    file: "server/utils/vectorDbProviders/lance/index.js",
    perche: "Rende disponibili le funzioni di retrieval INABOX in questo file.",
    cerca: `const { VectorDatabase } = require("../base");
const path = require("path");`,
    sostituisci: `const { VectorDatabase } = require("../base");
const path = require("path");
const inabox = require("../../inabox/retrieval");`,
  },

  {
    id: "lance-candidati",
    file: "server/utils/vectorDbProviders/lance/index.js",
    perche:
      "AnythingLLM chiede al bi-encoder max(10, min(50, 10% dei chunk)) " +
      "candidati. Su un archivio piccolo sono 10: se il chunk giusto per il " +
      "coseno e' quindicesimo, il reranker non lo vede nemmeno. Il reranker " +
      "puo' riordinare, non puo' recuperare cio' che non ha ricevuto. " +
      "Qui il numero diventa una scelta esplicita (INABOX_CANDIDATI).",
    cerca: `    const searchLimit = Math.max(
      10,
      Math.min(50, Math.ceil(totalEmbeddings * 0.1))
    );`,
    sostituisci: `    // [INABOX] Numero di candidati esplicito invece che proporzionale
    // alla dimensione dell'archivio. Vedi utils/inabox/retrieval.js.
    const searchLimit = inabox.limiteCandidati(totalEmbeddings);`,
  },

  {
    id: "lance-soglia-su-rerank",
    file: "server/utils/vectorDbProviders/lance/index.js",
    perche:
      "LA MODIFICA PIU' IMPORTANTE. In modalita' rerank, AnythingLLM " +
      "confronta la soglia con la similarita' COSENO, non con il punteggio " +
      "del cross-encoder: il rerank ordina ma non esclude mai nulla. Su una " +
      "domanda di cui in archivio non esiste risposta, l'LLM riceve comunque " +
      "i primi chunk per coseno e su quelli costruisce una risposta " +
      "plausibile e falsa, con tanto di citazione. Qui la soglia torna a " +
      "essere quella del reranker, come in ver01.",
    cerca: `        rerankResults.forEach((item) => {
          if (this.distanceToSimilarity(item._distance) < similarityThreshold)
            return;
          const { vector: _, ...rest } = item;`,
    sostituisci: `        rerankResults.forEach((item) => {
          // [INABOX] La soglia si applica al punteggio del reranker quando
          // c'e' (INABOX_SOGLIA_RERANK), al coseno quando non c'e'.
          if (
            !inabox.superaSoglia(
              item,
              this.distanceToSimilarity(item._distance),
              similarityThreshold
            )
          )
            return;
          const { vector: _, ...rest } = item;`,
  },

  {
    id: "lance-posizione-chunk",
    file: "server/utils/vectorDbProviders/lance/index.js",
    perche:
      "AnythingLLM non registra in quale POSIZIONE del documento si trova un " +
      "chunk, quindi non puo' risalire ai suoi vicini. Qui ogni chunk porta " +
      "con se' documento, indice e totale: tre campi che costano nulla e " +
      "abilitano l'espansione del contesto (vedi la modifica successiva). " +
      "Gli indici creati prima di questa modifica non li hanno: l'espansione " +
      "li salta senza errore, e si recuperano con `sincronizza.sh --forza`.",
    cerca: `          const vectorRecord = {
            id: uuidv4(),
            values: vector,
            // [DO NOT REMOVE]
            // LangChain will be unable to find your text if you embed manually and dont include the \`text\` key.
            // https://github.com/hwchase17/langchainjs/blob/2def486af734c0ca87285a48f1a04c057ab74bdf/langchain/src/vectorstores/pinecone.ts#L64
            metadata: { ...metadata, text: textChunks[i] },
          };`,
    sostituisci: `          const vectorRecord = {
            id: uuidv4(),
            values: vector,
            // [DO NOT REMOVE]
            // LangChain will be unable to find your text if you embed manually and dont include the \`text\` key.
            // https://github.com/hwchase17/langchainjs/blob/2def486af734c0ca87285a48f1a04c057ab74bdf/langchain/src/vectorstores/pinecone.ts#L64
            metadata: {
              ...metadata,
              text: textChunks[i],
              // [INABOX] Posizione del chunk nel documento: serve a ritrovare
              // i suoi vicini. Vedi utils/inabox/espansione.js.
              inabox_doc: docId,
              inabox_chunk: i,
              inabox_totale: textChunks.length,
            },
          };`,
  },

  {
    id: "espansione-del-contesto",
    file: "server/utils/vectorDbProviders/lance/index.js",
    perche:
      "AnythingLLM passa all'LLM esattamente i chunk trovati e niente altro. " +
      "Ma un'informazione aziendale sta quasi sempre a cavallo di piu' chunk: " +
      "la voce del listino in uno e il \"prezzi IVA esclusa\" in quello dopo, " +
      "l'articolo del contratto in uno e la sua deroga tre paragrafi piu' " +
      "giu'. Ne escono risposte formalmente corrette e mutile. Qui i chunk " +
      "trovati vengono allargati ai vicini (o al documento intero se e' " +
      "corto), come in ver01. L'allineamento con sourceDocuments resta 1:1, " +
      "quindi le citazioni mostrate all'utente non cambiano.",
    cerca: `    const { contextTexts, sourceDocuments } = result;
    const sources = sourceDocuments.map((metadata, i) => {`,
    sostituisci: `    const { contextTexts, sourceDocuments } = result;

    // [INABOX] Dai chunk trovati ai pezzi di documento da far leggere.
    // Modifica contextTexts sul posto; se fallisce lascia tutto com'era.
    await require("../../inabox/espansione").espandi({
      client,
      namespace,
      contextTexts,
      sourceDocuments,
    });

    const sources = sourceDocuments.map((metadata, i) => {`,
  },

  // =========================================================================
  // 13. CONTESTO: la cartella dice cio' che il documento da' per scontato
  // =========================================================================
  {
    id: "intestazione-percorso",
    file: "server/utils/TextSplitter/index.js",
    perche:
      "AnythingLLM mette in testa a ogni chunk <document_metadata> con il " +
      "solo NOME FILE. In un archivio aziendale il nome file non basta: di " +
      "\"contratto.pdf\" ce ne sono decine, e il contratto tipo dentro " +
      "Clienti/Bianchi Costruzioni/ non ripete mai il nome del cliente. " +
      "Misurato in ver01: il chunk giusto passa da 0.02 a 0.92 di punteggio " +
      "quando l'intestazione contiene il percorso ripulito.",
    cerca: `      title: {
        as: "sourceDocument",
        pluck: (metadata) => {
          return metadata?.title || null;
        },
      },`,
    sostituisci: `      title: {
        as: "sourceDocument",
        pluck: (metadata) => {
          // [INABOX] Quando il titolo e' un percorso relativo (lo e' per i
          // documenti sincronizzati dalla cartella aziendale) lo si rende
          // leggibile: "Clienti/Bianchi Costruzioni/2026/contratto.pdf"
          //   -> "Clienti > Bianchi Costruzioni > 2026 > contratto.pdf"
          const { percorsoLeggibile } = require("../inabox/percorso");
          return percorsoLeggibile(metadata?.title) || null;
        },
      },`,
  },

  // =========================================================================
  // 14-15. DEFAULT AZIENDALI
  // =========================================================================
  {
    id: "prompt-di-sistema-italiano",
    file: "server/models/systemSettings.js",
    perche:
      "Il prompt di sistema di AnythingLLM chiede di rispondere alla domanda: " +
      "non vieta di usare la conoscenza generale del modello, non impone di " +
      "citare la fonte, ed e' in inglese (su cui un modello piccolo tende a " +
      "rispondere in inglese anche a domande italiane). Questo e' il prompt " +
      "della ver01: tre regole inderogabili, non uno stile.",
    cerca: `  saneDefaultSystemPrompt:
    "Given the following conversation, relevant context, and a follow up question, reply with an answer to the current question the user is asking. The current date and time is {datetime}. Return only your response to the question given the above information following the users instructions as needed.",`,
    sostituisci: `  saneDefaultSystemPrompt:
    require("../utils/inabox/workspace").PROMPT_AZIENDALE,`,
  },

  {
    id: "default-workspace-aziendale",
    file: "server/models/workspace.js",
    perche:
      "I default di AnythingLLM sono da assistente generalista: chatMode " +
      "\"automatic\" (l'LLM puo' rispondere di testa sua quando i documenti " +
      "non bastano), nessun reranking, temperatura del modello. Per un " +
      "archivio aziendale vanno rovesciati tutti. Vedi " +
      "utils/inabox/workspace.js per la tabella con i perche'.",
    cerca: `      const workspace = await prisma.workspaces.create({
        data: {
          name: this.validations.name(name),
          chatMode: "automatic",
          ...this.validateFields(additionalFields),
          slug,
        },
      });`,
    sostituisci: `      const workspace = await prisma.workspaces.create({
        data: {
          name: this.validations.name(name),
          // [INABOX] Default da archivio aziendale al posto di
          // chatMode: "automatic". Restano sovrascrivibili da chi crea.
          ...require("../utils/inabox/workspace").PREDEFINITI,
          ...this.validateFields(additionalFields),
          slug,
        },
      });`,
  },

  // =========================================================================
  // 16. DIAGNOSTICA
  // =========================================================================
  {
    id: "riquadro-di-avvio",
    file: "server/utils/boot/index.js",
    perche:
      "AnythingLLM all'avvio stampa una ventina di righe non correlate e " +
      "nessun riepilogo. Quando dal cliente \"non trova piu' niente\", serve " +
      "un blocco nei log che dica subito se qualcuno ha cambiato modello, " +
      "alzato la soglia, spento l'offline o puntato a uno workspace " +
      "sbagliato. Porting di stampa_configurazione() della ver01.",
    cerca: `  app
    .listen(port, async () => {
      await migrateWebBrowsingToDefault(); // must run before markOnboarded() so a fresh instance is not mistaken for an existing one.
      await markOnboarded();`,
    sostituisci: `  app
    .listen(port, async () => {
      await migrateWebBrowsingToDefault(); // must run before markOnboarded() so a fresh instance is not mistaken for an existing one.
      await markOnboarded();
      await require("../inabox/avvio").stampaRiquadro();`,
  },

  // =========================================================================
  // 17-19. INTERFACCIA
  // =========================================================================
  {
    id: "lingua-predefinita-italiano",
    file: "frontend/src/i18n.js",
    perche:
      "La lingua di ripiego e' l'inglese: un dipendente che apre " +
      "l'interfaccia da un browser configurato in inglese (capita, sui Mac " +
      "aziendali) vede tutto in inglese. Per un prodotto venduto in Italia " +
      "il ripiego giusto e' l'italiano. L'inglese resta come secondo ripiego: " +
      "se una versione nuova di AnythingLLM introduce chiavi non ancora " +
      "tradotte, l'utente vede la frase in inglese invece del nome della " +
      "chiave (\"settings.llm.title\"), che sarebbe molto peggio.",
    cerca: `    fallbackLng: "en",`,
    sostituisci: `    // [INABOX] prodotto italiano: il ripiego e' l'italiano, poi l'inglese.
    fallbackLng: ["it", "en"],`,
  },

  {
    id: "tema-inabox",
    file: "frontend/src/main.jsx",
    perche:
      "Carica il foglio di stile INABOX dopo quello di AnythingLLM, cosi' " +
      "che le variabili di tema (che AnythingLLM definisce tutte su :root) " +
      "vengano ridefinite senza toccare index.css, che e' lungo 1200 righe " +
      "e cambia a ogni versione.",
    cerca: `import "@/index.css";`,
    sostituisci: `import "@/index.css";
import "@/inabox.css"; // [INABOX] tema e marchio - deve stare DOPO index.css`,
  },

  {
    id: "niente-link-esterni",
    file: "frontend/src/components/SettingsSidebar/index.jsx",
    perche:
      "Nel menu impostazioni il numero di versione e' un link alle release " +
      "di AnythingLLM su GitHub. Su un'appliance venduta col nostro marchio " +
      "e' fuori posto, e su una macchina isolata e' un link che non " +
      "funziona: diventa un'etichetta e basta.",
    cerca: `function AppVersion() {
  const { version, isLoading } = useAppVersion();
  if (isLoading) return null;
  return (
    <Link
      to={\`https://github.com/Mintplex-Labs/anything-llm/releases/tag/v\${version}\`}
      target="_blank"
      rel="noreferrer"
      className="text-theme-text-secondary light:opacity-80 opacity-50 text-xs mx-3"
    >
      v{version}
    </Link>
  );
}`,
    sostituisci: `function AppVersion() {
  // [INABOX] Etichetta, non collegamento: sull'appliance non si esce.
  const { version, isLoading } = useAppVersion();
  if (isLoading) return null;
  return (
    <span className="text-theme-text-secondary light:opacity-80 opacity-50 text-xs mx-3">
      INABOX &middot; v{version}
    </span>
  );
}`,
  },
];
