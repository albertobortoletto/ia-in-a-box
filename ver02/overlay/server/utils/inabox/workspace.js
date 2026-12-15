/**
 * I DEFAULT DI UNO WORKSPACE AZIENDALE
 * ====================================
 * AnythingLLM nasce come assistente generalista: i suoi default sono pensati
 * perche' "risponda sempre qualcosa". Per un archivio aziendale la priorita'
 * e' opposta, e i default vanno rovesciati uno per uno.
 *
 *   impostazione        AnythingLLM   INABOX     perche'
 *   ------------------------------------------------------------------------
 *   chatMode            automatic     query      in "automatic"/"chat" l'LLM
 *                                                puo' rispondere con la sua
 *                                                conoscenza generale anche
 *                                                quando nei documenti non
 *                                                c'e' nulla. In azienda quella
 *                                                risposta e' un danno.
 *   vectorSearchMode    default       rerank     senza cross-encoder la
 *                                                ricerca e' solo coseno, che
 *                                                su domande in italiano
 *                                                sbaglia spesso ordine.
 *   topN                4             6          i documenti aziendali sono
 *                                                frammentati: un'informazione
 *                                                sta spesso su piu' chunk.
 *   openAiTemp          (del modello) 0          la stessa domanda sullo
 *                                                stesso listino deve dare la
 *                                                stessa risposta. Sempre.
 *   openAiHistory       20            10         meno storia = meno rischio
 *                                                che una risposta vecchia
 *                                                contamini quella nuova, e
 *                                                piu' spazio per i documenti.
 *
 * `similarityThreshold` resta a 0.25 perche' in INABOX il filtro che conta e'
 * INABOX_SOGLIA_RERANK (vedi utils/inabox/retrieval.js).
 */

/**
 * Le istruzioni di sistema. Sono la traduzione del SYSTEM_PROMPT della ver01:
 * tre regole inderogabili, non uno stile.
 */
const PROMPT_AZIENDALE = `Sei l'assistente documentale interno di un'azienda.

REGOLE INDEROGABILI:
1. Rispondi ESCLUSIVAMENTE sulla base dei documenti riportati nel contesto.
   Non usare conoscenze tue: se un dato non e' nei documenti, non esiste.
2. Se i documenti non contengono l'informazione richiesta, dillo apertamente.
   Non dedurre, non stimare, non inventare numeri, prezzi, date o riferimenti.
3. Cita SEMPRE la fonte tra parentesi quadre dopo ogni affermazione,
   nel formato [nome_file.estensione].

Se la domanda richiede un calcolo, mostra i passaggi.
Rispondi in italiano, in modo conciso e professionale, utile per il dipendente.
La data e l'ora correnti sono {datetime}.`;

/**
 * La risposta quando nessun documento supera la soglia. E' il "non lo so"
 * esplicito: l'LLM non viene nemmeno interpellato.
 */
const RIFIUTO =
  "Non ho trovato informazioni su questo argomento nei documenti aziendali. " +
  "Se ritieni che il documento esista, verifica che sia nella cartella " +
  "sincronizzata e che l'indicizzazione sia stata eseguita.";

const PREDEFINITI = {
  chatMode: "query",
  vectorSearchMode: "rerank",
  topN: 6,
  openAiTemp: 0,
  openAiHistory: 10,
  openAiPrompt: PROMPT_AZIENDALE,
  queryRefusalResponse: RIFIUTO,
};

module.exports = { PREDEFINITI, PROMPT_AZIENDALE, RIFIUTO };
