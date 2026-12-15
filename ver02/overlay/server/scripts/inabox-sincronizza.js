#!/usr/bin/env node
/**
 * SINCRONIZZAZIONE DELLA CARTELLA AZIENDALE
 * =========================================
 * Porting di `ingestion/ingest.py` della ver01.
 *
 * AnythingLLM indicizza solo cio' che qualcuno TRASCINA nella sua interfaccia,
 * un file alla volta. In un'azienda i documenti stanno gia' su una cartella di
 * rete, dentro un albero che nessuno ha voglia di ricaricare a mano - e che
 * cambia ogni giorno. Senza questo pezzo, il sistema nasce gia' vecchio.
 *
 * Cosa fa, in ordine:
 *   1. scorre INABOX_CARTELLA_DOCUMENTI ricorsivamente, sottocartelle comprese;
 *   2. salta cio' che non e' un documento (temporanei di Office, file di
 *      sistema, formati non leggibili) dicendo sempre COSA salta e perche';
 *   3. reindicizza solo i file NUOVI o MODIFICATI (confronto su data+dimensione);
 *   4. passa a ogni documento il suo PERCORSO RELATIVO come titolo, cosi' che
 *      l'albero di cartelle diventi contesto per l'embedding (vedi
 *      utils/inabox/percorso.js);
 *   5. toglie dall'indice i documenti spariti dal disco: senza questo passaggio
 *      il sistema continuerebbe a citare file che l'utente non trova piu'.
 *
 * Uso:
 *     cd server && node scripts/inabox-sincronizza.js
 *     cd server && node scripts/inabox-sincronizza.js --forza     (reindicizza tutto)
 *     cd server && node scripts/inabox-sincronizza.js --simula    (non scrive nulla)
 *
 * Si esegue a mano la prima volta e poi da launchd/cron (vedi
 * config/com.inabox.sincronizza.plist).
 */

process.env.NODE_ENV === "development"
  ? require("dotenv").config({ path: `.env.${process.env.NODE_ENV}` })
  : require("dotenv").config();

const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const config = require("../utils/inabox/config");
const { percorsoLeggibile } = require("../utils/inabox/percorso");

// ---------------------------------------------------------------------------
// COSA SI LEGGE E COSA NO
// ---------------------------------------------------------------------------

/** Formati che il collector di AnythingLLM sa convertire in testo. */
const FORMATI_SUPPORTATI = new Set([
  ".txt", ".md", ".org", ".adoc", ".rst", ".html", ".csv", ".json",
  ".docx", ".pptx", ".xlsx", ".odt", ".odp", ".pdf", ".epub", ".mbox",
]);

/**
 * Formati che esistono ancora in ogni azienda ma che nessuna libreria
 * moderna legge. Vanno segnalati, non ignorati in silenzio: il cliente deve
 * sapere che quei file NON sono nell'indice, altrimenti si fidera' di una
 * ricerca incompleta.
 */
const FORMATI_OBSOLETI = {
  ".doc": "Word 97-2003: va riaperto e risalvato come .docx",
  ".xls": "Excel 97-2003: va riaperto e risalvato come .xlsx",
  ".ppt": "PowerPoint 97-2003: va riaperto e risalvato come .pptx",
  ".pub": "Publisher: nessun lettore disponibile",
  ".msg": "messaggio Outlook: esportare la cartella in formato .mbox",
  ".eml": "messaggio e-mail singolo: esportare la cartella in formato .mbox",
  ".xlsm": "Excel con macro: va risalvato come .xlsx (le macro non servono all'indice)",
};

/** Cartelle di sistema o di lavoro: non contengono mai documenti aziendali. */
const CARTELLE_IGNORATE = new Set([
  ".git", ".svn", "__pycache__", "node_modules", ".venv",
  "$recycle.bin", "system volume information", ".trash", ".trashes",
  ".spotlight-v100", ".fseventsd", ".documentrevisions-v100", ".temporaryitems",
]);

// ---------------------------------------------------------------------------
// STAMPA
// ---------------------------------------------------------------------------

const COLORI = { verde: "\x1b[32m", giallo: "\x1b[33m", rosso: "\x1b[31m", grigio: "\x1b[90m", fine: "\x1b[0m" };
const ok = (t) => console.log(`${COLORI.verde}[+]${COLORI.fine} ${t}`);
const info = (t) => console.log(`${COLORI.grigio}[i]${COLORI.fine} ${t}`);
const avviso = (t) => console.log(`${COLORI.giallo}[!]${COLORI.fine} ${t}`);
const errore = (t) => console.log(`${COLORI.rosso}[x]${COLORI.fine} ${t}`);

// ---------------------------------------------------------------------------
// STATO: cosa e' gia' indicizzato, e in quale versione
// ---------------------------------------------------------------------------

/**
 * La "firma" di un file: percorso + data di modifica + dimensione.
 * E' l'equivalente degli ID deterministici di ver01 (uuid5 su fonte:indice):
 * serve a non rifare il lavoro su cio' che non e' cambiato. Reindicizzare
 * 4000 documenti ogni notte perche' non si sa quali siano cambiati e' la
 * differenza fra una sincronizzazione da 40 secondi e una da 3 ore.
 *
 * Non si usa l'hash del contenuto: su una cartella di rete leggere tutti i
 * byte di tutti i file per decidere se leggerli costa quanto leggerli.
 */
function firma(statistiche) {
  return `${Math.round(statistiche.mtimeMs)}:${statistiche.size}`;
}

function leggiStato() {
  try {
    return JSON.parse(fs.readFileSync(config.STATO_SINCRONIZZAZIONE, "utf8"));
  } catch {
    return { versione: 1, workspace: null, documenti: {} };
  }
}

function scriviStato(stato) {
  fs.mkdirSync(path.dirname(config.STATO_SINCRONIZZAZIONE), { recursive: true });
  fs.writeFileSync(config.STATO_SINCRONIZZAZIONE, JSON.stringify(stato, null, 2), "utf8");
}

// ---------------------------------------------------------------------------
// SCANSIONE
// ---------------------------------------------------------------------------

/**
 * Elenca i file della cartella aziendale, ricorsivamente, con il loro percorso
 * RELATIVO alla radice. Relativo e non assoluto perche' l'archivio puo' cambiare
 * posizione (o essere montato diversamente) senza invalidare l'indice.
 */
function* scansiona(radice, relativo = "") {
  const corrente = path.join(radice, relativo);
  let voci;
  try {
    voci = fs.readdirSync(corrente, { withFileTypes: true });
  } catch (e) {
    errore(`${relativo || "."}: cartella non leggibile (${e.code}). Permessi del volume di rete?`);
    return;
  }

  for (const voce of voci) {
    const relativoVoce = relativo ? path.posix.join(relativo, voce.name) : voce.name;

    if (voce.isDirectory()) {
      if (CARTELLE_IGNORATE.has(voce.name.toLowerCase())) continue;
      if (voce.name.startsWith(".")) continue;
      yield* scansiona(radice, relativoVoce);
      continue;
    }
    if (!voce.isFile()) continue;             // link simbolici, socket, dispositivi
    if (voce.name.startsWith(".")) continue;  // .DS_Store e compagnia
    yield relativoVoce;
  }
}

// ---------------------------------------------------------------------------
// MAIN
// ---------------------------------------------------------------------------

async function main() {
  const argomenti = process.argv.slice(2);
  const forza = argomenti.includes("--forza");
  const simula = argomenti.includes("--simula");

  const radice = config.CARTELLA_DOCUMENTI;
  if (!radice) {
    errore("INABOX_CARTELLA_DOCUMENTI non e' impostata in server/.env.");
    errore('Esempio:  INABOX_CARTELLA_DOCUMENTI="/Volumes/Condivisi/Documenti"');
    process.exit(1);
  }
  if (!fs.existsSync(radice)) {
    errore(`La cartella "${radice}" non esiste.`);
    errore("Se e' un volume di rete, verifica che sia montato (Finder > Vai > Connessione al server).");
    process.exit(1);
  }

  const { Workspace } = require("../models/workspace");
  const { Document } = require("../models/documents");
  const { CollectorApi } = require("../utils/collectorApi");

  const collector = new CollectorApi();
  if (!(await collector.online())) {
    errore("Il collector non risponde. Avvialo prima (yarn dev:collector oppure ./scripts/avvia.sh).");
    process.exit(1);
  }

  const slug = config.WORKSPACE_SINCRONIZZATO;
  const workspace = await Workspace.get({ slug });
  if (!workspace) {
    errore(`Lo workspace "${slug}" non esiste.`);
    errore("Crealo dall'interfaccia, oppure con: node scripts/inabox-prepara-workspace.js");
    process.exit(1);
  }

  console.log("");
  console.log("=".repeat(78));
  console.log(`  INABOX  |  sincronizzazione archivio${simula ? "  (SIMULAZIONE)" : ""}`);
  console.log("=".repeat(78));
  info(`cartella:  ${radice}`);
  info(`workspace: ${workspace.name} (${slug})`);
  console.log("");

  const stato = leggiStato();
  // Cambiare workspace invalida lo stato: i documenti vecchi stanno altrove.
  if (stato.workspace && stato.workspace !== slug) {
    avviso(`lo stato precedente riguardava lo workspace "${stato.workspace}": riparto da zero.`);
    stato.documenti = {};
  }
  stato.workspace = slug;

  // --- 1. scansione -------------------------------------------------------
  const daIndicizzare = [];
  const presenti = new Set();
  let saltati = 0;

  for (const relativo of scansiona(radice)) {
    const assoluto = path.join(radice, relativo);
    const nome = path.basename(relativo);
    const estensione = path.extname(nome).toLowerCase();

    // I file temporanei che Office crea mentre un documento e' aperto.
    if (nome.startsWith("~$")) continue;

    if (FORMATI_OBSOLETI[estensione]) {
      avviso(`${relativo}: non letto - ${FORMATI_OBSOLETI[estensione]}`);
      saltati += 1;
      continue;
    }
    if (!FORMATI_SUPPORTATI.has(estensione)) {
      info(`${relativo}: formato ${estensione || "(nessuno)"} non gestito, ignorato`);
      saltati += 1;
      continue;
    }

    let statistiche;
    try {
      statistiche = fs.statSync(assoluto);
    } catch (e) {
      errore(`${relativo}: non leggibile (${e.code})`);
      saltati += 1;
      continue;
    }

    const mb = statistiche.size / (1024 * 1024);
    if (mb > config.MAX_MB_FILE) {
      avviso(`${relativo}: ${mb.toFixed(0)} MB, oltre il limite di ${config.MAX_MB_FILE} MB - saltato`);
      saltati += 1;
      continue;
    }
    if (statistiche.size === 0) {
      info(`${relativo}: file vuoto, ignorato`);
      saltati += 1;
      continue;
    }

    presenti.add(relativo);
    const firmaAttuale = firma(statistiche);
    const registrato = stato.documenti[relativo];

    if (!forza && registrato && registrato.firma === firmaAttuale) continue;
    daIndicizzare.push({ relativo, assoluto, firma: firmaAttuale, gia: !!registrato });
  }

  // --- 2. documenti spariti dal disco ------------------------------------
  const spariti = Object.keys(stato.documenti).filter((r) => !presenti.has(r));

  console.log("");
  info(`documenti presenti:      ${presenti.size}`);
  info(`da indicizzare:          ${daIndicizzare.length}` +
       (forza ? "  (--forza: tutti)" : ""));
  info(`rimossi dal disco:       ${spariti.length}`);
  info(`saltati:                 ${saltati}`);
  console.log("");

  if (simula) {
    for (const d of daIndicizzare) console.log(`   + ${d.relativo}  ->  "${percorsoLeggibile(d.relativo)}"`);
    for (const r of spariti) console.log(`   - ${r}`);
    console.log("\n(simulazione: nessuna modifica scritta)\n");
    return;
  }

  // --- 3. rimozione dei spariti ------------------------------------------
  if (spariti.length) {
    const percorsi = spariti.map((r) => stato.documenti[r].location).filter(Boolean);
    if (percorsi.length) await Document.removeDocuments(workspace, percorsi);
    for (const r of spariti) {
      delete stato.documenti[r];
      ok(`${r}: non esiste piu' sul disco, rimosso dall'indice`);
    }
    scriviStato(stato);
  }

  // --- 4. indicizzazione --------------------------------------------------
  const hotdir = path.resolve(__dirname, "../../collector/hotdir");
  fs.mkdirSync(hotdir, { recursive: true });

  let indicizzati = 0;
  let falliti = 0;

  for (const [indice, documento] of daIndicizzare.entries()) {
    const progresso = `[${indice + 1}/${daIndicizzare.length}]`;

    // Un documento modificato va PRIMA tolto dall'indice: senza, i chunk della
    // versione vecchia restano e il sistema cita due versioni dello stesso file.
    if (documento.gia && stato.documenti[documento.relativo]?.location) {
      await Document.removeDocuments(workspace, [stato.documenti[documento.relativo].location]);
    }

    // Il collector legge dalla sua hotdir e CANCELLA il file dopo averlo
    // convertito: si lavora su una copia, l'originale sulla cartella di rete
    // non viene mai toccato.
    const nomeTemporaneo = `${crypto.randomUUID()}${path.extname(documento.relativo)}`;
    const temporaneo = path.join(hotdir, nomeTemporaneo);

    try {
      fs.copyFileSync(documento.assoluto, temporaneo);
    } catch (e) {
      errore(`${progresso} ${documento.relativo}: copia fallita (${e.code})`);
      falliti += 1;
      continue;
    }

    // IL PUNTO CHE CONTA: `title` e' il percorso RELATIVO, non il nome file.
    // Da li' utils/inabox/percorso.js ricava l'intestazione che finisce in
    // testa a ogni chunk, e l'albero di cartelle diventa contesto per
    // l'embedding invece che informazione buttata via.
    const risposta = await collector.processDocument(nomeTemporaneo, {
      title: documento.relativo,
      docAuthor: "Archivio aziendale",
      description: percorsoLeggibile(documento.relativo),
      docSource: `documento sincronizzato da ${radice}`,
      chunkSource: `file://${documento.assoluto}`,
    });

    // Se il collector e' morto a meta' la copia resta li': va tolta comunque.
    if (fs.existsSync(temporaneo)) {
      try { fs.unlinkSync(temporaneo); } catch { /* il collector l'ha gia' tolta */ }
    }

    if (!risposta?.success || !risposta?.documents?.length) {
      errore(`${progresso} ${documento.relativo}: ${risposta?.reason || "conversione fallita"}`);
      falliti += 1;
      continue;
    }

    const location = risposta.documents[0].location;
    const { failedToEmbed = [] } = await Document.addDocuments(workspace, [location]);
    if (failedToEmbed.length) {
      errore(`${progresso} ${documento.relativo}: indicizzazione fallita`);
      falliti += 1;
      continue;
    }

    stato.documenti[documento.relativo] = { firma: documento.firma, location, indicizzatoIl: new Date().toISOString() };
    indicizzati += 1;
    ok(`${progresso} ${documento.relativo}  ->  "${percorsoLeggibile(documento.relativo)}"`);

    // Si salva a ogni documento: se la sincronizzazione viene interrotta
    // (macchina spenta, volume smontato) al rilancio si riparte da qui invece
    // che da capo.
    scriviStato(stato);
  }

  console.log("");
  console.log("=".repeat(78));
  console.log(`  indicizzati: ${indicizzati}   rimossi: ${spariti.length}   ` +
              `falliti: ${falliti}   invariati: ${presenti.size - daIndicizzare.length}`);
  console.log("=".repeat(78) + "\n");

  if (falliti)
    avviso(`${falliti} documenti non sono nell'indice. Il piu' delle volte sono ` +
           "PDF scansionati senza testo: servirebbe l'OCR (vedi docs/OPERATIVITA.md).");
}

main()
  .then(() => process.exit(0))
  .catch((e) => {
    errore(e.message);
    console.error(e.stack);
    process.exit(1);
  });
