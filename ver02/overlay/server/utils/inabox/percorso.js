/**
 * IL PERCORSO DELLA CARTELLA COME CONTESTO DEL CHUNK
 * ==================================================
 * Porting diretto di `percorso_leggibile()` della ver01.
 *
 * In un archivio aziendale LA CARTELLA DICE CIO' CHE IL DOCUMENTO DA' PER
 * SCONTATO: il contratto tipo non ripete il nome del cliente, perche' chi lo
 * apre sa gia' dove si trova. Il modello no, se non glielo diciamo.
 *
 *     Clienti/Bianchi Costruzioni/2026/Contratti/contratto.pdf
 *     -> "Clienti > Bianchi Costruzioni > 2026 > Contratti > contratto.pdf"
 *
 * Misurato in ver01 su un chunk del contratto tipo (l'ART. 4, che non nomina
 * nessun cliente) con la domanda "Che contratto abbiamo con Bianchi
 * Costruzioni?":
 *     senza intestazione        0.0004
 *     solo nome file            0.0214
 *     con il percorso ripulito  0.9155
 * e con il cliente SBAGLIATO resta 0.0006: e' informazione, non rumore.
 *
 * AnythingLLM mette gia' in testa a ogni chunk un blocco
 * <document_metadata>sourceDocument: ...</document_metadata>, ma quel campo
 * contiene il solo NOME FILE. Questo modulo lo trasforma nel percorso
 * leggibile quando il titolo e' un percorso relativo, cosa che accade per tutti
 * i documenti che arrivano dalla sincronizzazione della cartella aziendale.
 */

const config = require("./config");

/**
 * Nomi di cartella che non dicono nulla su cosa c'e' dentro: vanno tolti
 * dall'intestazione, altrimenti diluiscono il chunk con parole inutili.
 * Da estendere sul campo, guardando l'albero del cliente.
 */
const CARTELLE_GENERICHE = new Set([
  "documenti",
  "documenti condivisi",
  "condivisi",
  "condivisa",
  "archivio",
  "archivio generale",
  "scansioni",
  "varie",
  "nuova cartella",
  "temp",
  "tmp",
  "da sistemare",
  "desktop",
  "download",
  "downloads",
  "file",
  "files",
  "dati",
  "data",
  "generale",
  "materiale",
  "shared",
  "documents",
]);

/**
 * Da percorso relativo a intestazione leggibile.
 * Se il valore non e' un percorso (non contiene separatori) viene restituito
 * invariato: e' il caso dei documenti caricati a mano dall'interfaccia, che
 * hanno per titolo il solo nome file.
 *
 * @param {string|null} fonte
 * @returns {string|null}
 */
function percorsoLeggibile(fonte) {
  if (!fonte || typeof fonte !== "string") return fonte || null;

  const parti = fonte
    .replace(/\\/g, "/")
    .split("/")
    .filter((p) => p && p !== ".");
  if (parti.length === 0) return fonte;
  if (parti.length === 1) return parti[0];

  const cartelle = parti
    .slice(0, -1)
    .filter((p) => !CARTELLE_GENERICHE.has(p.trim().toLowerCase()));

  const tenute = cartelle.slice(-config.LIVELLI_PERCORSO);
  return [...tenute, parti[parti.length - 1]].join(" > ");
}

module.exports = { percorsoLeggibile, CARTELLE_GENERICHE };
