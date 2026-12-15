#!/usr/bin/env node
/**
 * COSTRUZIONE DELL'ALBERO INABOX
 * ==============================
 * Prende i sorgenti di AnythingLLM, ci copia sopra i file INABOX e applica le
 * modifiche dichiarate in patch/patches.js. Il risultato e' un albero
 * AnythingLLM normale, che si installa e si avvia con i suoi comandi.
 *
 * Uso:
 *   node patch/applica.js --sorgente ../anything-llm-master/anything-llm-master \\
 *                         --destinazione ./app
 *   node patch/applica.js --verifica       controlla le ancore senza scrivere
 *   node patch/applica.js --elenco         stampa l'elenco delle modifiche
 *
 * SE UNA MODIFICA NON SI APPLICA
 * ------------------------------
 * Significa che un aggiornamento di AnythingLLM ha toccato proprio quella
 * riga. Lo script si ferma e dice quale. Va riletto il codice nuovo a monte e
 * aggiornata l'ancora in patch/patches.js: e' mezz'ora di lavoro, ed e' il
 * prezzo (basso) per non scoprire il problema in produzione.
 */

const fs = require("fs");
const path = require("path");
const modifiche = require("./patches");

const RADICE = path.resolve(__dirname, "..");
const OVERLAY = path.resolve(RADICE, "overlay");

/**
 * Cartelle dei sorgenti che non servono a un'appliance aziendale e che
 * pesano da sole piu' di tutto il resto (open-computer: 49 MB).
 * Non copiarle accorcia l'installazione e riduce la superficie da mantenere.
 */
const DA_NON_COPIARE = new Set([
  "node_modules",
  ".git",
  "open-computer",
  "browser-extension",
  "cloud-deployments",
  "images",
  ".github",
  ".devcontainer",
]);

const COLORI = { verde: "\x1b[32m", giallo: "\x1b[33m", rosso: "\x1b[31m", grigio: "\x1b[90m", fine: "\x1b[0m" };
const ok = (t) => console.log(`${COLORI.verde}[+]${COLORI.fine} ${t}`);
const info = (t) => console.log(`${COLORI.grigio}[i]${COLORI.fine} ${t}`);
const avviso = (t) => console.log(`${COLORI.giallo}[!]${COLORI.fine} ${t}`);
const errore = (t) => console.log(`${COLORI.rosso}[x]${COLORI.fine} ${t}`);

function argomento(nome, predefinito = null) {
  const indice = process.argv.indexOf(`--${nome}`);
  return indice === -1 ? predefinito : process.argv[indice + 1];
}

function copiaAlbero(sorgente, destinazione, filtro = null) {
  let copiati = 0;
  for (const voce of fs.readdirSync(sorgente, { withFileTypes: true })) {
    if (filtro && filtro(voce.name)) continue;
    const da = path.join(sorgente, voce.name);
    const a = path.join(destinazione, voce.name);
    if (voce.isDirectory()) {
      fs.mkdirSync(a, { recursive: true });
      copiati += copiaAlbero(da, a, filtro);
    } else if (voce.isFile()) {
      fs.copyFileSync(da, a);
      copiati += 1;
    }
  }
  return copiati;
}

function elencaFile(radice, base = radice) {
  const risultato = [];
  for (const voce of fs.readdirSync(radice, { withFileTypes: true })) {
    const percorso = path.join(radice, voce.name);
    if (voce.isDirectory()) risultato.push(...elencaFile(percorso, base));
    else risultato.push(path.relative(base, percorso).split(path.sep).join("/"));
  }
  return risultato;
}

// ---------------------------------------------------------------------------

function elenco() {
  console.log("\nModifiche INABOX ai file di AnythingLLM\n" + "=".repeat(78));
  const perFile = new Map();
  for (const m of modifiche) {
    if (!perFile.has(m.file)) perFile.set(m.file, []);
    perFile.get(m.file).push(m);
  }
  for (const [file, gruppo] of perFile) {
    console.log(`\n${file}`);
    for (const m of gruppo) {
      console.log(`  - ${m.id}`);
      console.log(`    ${COLORI.grigio}${m.perche.replace(/(.{72})/g, "$1\n    ")}${COLORI.fine}`);
    }
  }
  console.log("");
  info(`${modifiche.length} modifiche su ${perFile.size} file`);
  const nuovi = fs.existsSync(OVERLAY) ? elencaFile(OVERLAY) : [];
  info(`${nuovi.length} file nuovi (overlay/)`);
  for (const f of nuovi) console.log(`    + ${f}`);
  console.log("");
}

function applicaModifiche(destinazione, soloVerifica = false) {
  const falliti = [];
  const applicati = [];

  for (const modifica of modifiche) {
    const percorso = path.resolve(destinazione, modifica.file);

    if (!fs.existsSync(percorso)) {
      falliti.push({ modifica, motivo: "il file non esiste" });
      continue;
    }

    const contenuto = fs.readFileSync(percorso, "utf8");

    // Gia' applicata? Si riconosce perche' il testo nuovo c'e' e il vecchio no.
    if (!contenuto.includes(modifica.cerca) && contenuto.includes(modifica.sostituisci)) {
      applicati.push({ modifica, gia: true });
      continue;
    }

    const occorrenze = contenuto.split(modifica.cerca).length - 1;
    if (occorrenze === 0) {
      falliti.push({ modifica, motivo: "ancora non trovata (il file a monte e' cambiato)" });
      continue;
    }
    if (occorrenze > 1) {
      falliti.push({ modifica, motivo: `ancora ambigua: compare ${occorrenze} volte` });
      continue;
    }

    if (!soloVerifica)
      fs.writeFileSync(percorso, contenuto.replace(modifica.cerca, modifica.sostituisci), "utf8");
    applicati.push({ modifica, gia: false });
  }

  return { applicati, falliti };
}

function main() {
  if (process.argv.includes("--elenco")) return elenco();

  const soloVerifica = process.argv.includes("--verifica");
  const sorgente = argomento("sorgente");
  const destinazione = path.resolve(argomento("destinazione", path.join(RADICE, "app")));

  console.log("");
  console.log("=".repeat(78));
  console.log(`  INABOX  |  costruzione dell'albero applicativo${soloVerifica ? "  (VERIFICA)" : ""}`);
  console.log("=".repeat(78));

  // --- 1. sorgenti ---------------------------------------------------------
  if (sorgente) {
    const sorgenteRisolto = path.resolve(sorgente);
    if (!fs.existsSync(path.join(sorgenteRisolto, "server", "index.js"))) {
      errore(`"${sorgenteRisolto}" non sembra l'albero di AnythingLLM.`);
      errore("Deve contenere server/, frontend/ e collector/.");
      process.exit(1);
    }
    if (soloVerifica) {
      info(`sorgente: ${sorgenteRisolto} (non copiato: --verifica)`);
    } else {
      info(`copio i sorgenti di AnythingLLM...`);
      fs.mkdirSync(destinazione, { recursive: true });
      const copiati = copiaAlbero(sorgenteRisolto, destinazione, (nome) => DA_NON_COPIARE.has(nome));
      ok(`${copiati} file copiati in ${destinazione}`);
      info(`escluse: ${[...DA_NON_COPIARE].join(", ")}`);
    }
  } else {
    info(`sorgenti non ricopiati (nessun --sorgente): lavoro su ${destinazione}`);
  }

  const bersaglio = soloVerifica && sorgente ? path.resolve(sorgente) : destinazione;
  if (!fs.existsSync(path.join(bersaglio, "server", "index.js"))) {
    errore(`"${bersaglio}" non contiene un albero AnythingLLM.`);
    errore("Indica --sorgente la prima volta.");
    process.exit(1);
  }

  // --- 2. overlay ----------------------------------------------------------
  if (!soloVerifica && fs.existsSync(OVERLAY)) {
    const nuovi = elencaFile(OVERLAY);
    for (const relativo of nuovi) {
      const a = path.resolve(bersaglio, relativo);
      fs.mkdirSync(path.dirname(a), { recursive: true });
      fs.copyFileSync(path.resolve(OVERLAY, relativo), a);
    }
    ok(`${nuovi.length} file INABOX copiati (overlay/)`);
  }

  // --- 3. modifiche --------------------------------------------------------
  const { applicati, falliti } = applicaModifiche(bersaglio, soloVerifica);

  const nuoveApplicate = applicati.filter((a) => !a.gia).length;
  const gia = applicati.filter((a) => a.gia).length;
  if (soloVerifica) ok(`${applicati.length}/${modifiche.length} modifiche verificate`);
  else ok(`${nuoveApplicate} modifiche applicate${gia ? `, ${gia} gia' presenti` : ""}`);

  if (falliti.length) {
    console.log("");
    errore(`${falliti.length} modifiche NON applicate:`);
    console.log("");
    for (const { modifica, motivo } of falliti) {
      console.log(`  ${COLORI.rosso}${modifica.id}${COLORI.fine}  (${modifica.file})`);
      console.log(`     motivo:  ${motivo}`);
      console.log(`     perche' serve: ${modifica.perche.slice(0, 120)}...`);
      console.log("");
    }
    avviso("Leggi le righe corrispondenti nel sorgente aggiornato di AnythingLLM");
    avviso("e correggi l'ancora in patch/patches.js. NON proseguire l'installazione:");
    avviso("l'albero risultante sarebbe AnythingLLM con solo una parte delle nostre modifiche.");
    console.log("");
    process.exit(1);
  }

  // --- 4. registro ---------------------------------------------------------
  if (!soloVerifica) {
    const registro = {
      costruitoIl: new Date().toISOString(),
      versioneAnythingLLM: leggiVersioneUpstream(bersaglio),
      modificheApplicate: modifiche.map((m) => m.id),
      fileNuovi: fs.existsSync(OVERLAY) ? elencaFile(OVERLAY) : [],
    };
    fs.writeFileSync(
      path.join(bersaglio, "INABOX-BUILD.json"),
      JSON.stringify(registro, null, 2),
      "utf8"
    );
    ok(`registro scritto in ${path.join(bersaglio, "INABOX-BUILD.json")}`);
  }

  console.log("");
  console.log("=".repeat(78));
  if (!soloVerifica) console.log("  Prossimo passo:  ./scripts/01_installa.sh");
  console.log("=".repeat(78) + "\n");
}

function leggiVersioneUpstream(albero) {
  try {
    return JSON.parse(fs.readFileSync(path.join(albero, "package.json"), "utf8")).version;
  } catch {
    return "sconosciuta";
  }
}

main();
