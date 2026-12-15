#!/usr/bin/env node
/**
 * PREPARAZIONE DELLO WORKSPACE AZIENDALE
 * ======================================
 * Crea (o riallinea) lo workspace in cui finiscono i documenti sincronizzati,
 * applicando i default INABOX descritti in utils/inabox/workspace.js.
 *
 * Va eseguito:
 *   - una volta in installazione;
 *   - dopo ogni aggiornamento, perche' un aggiornamento di AnythingLLM puo'
 *     reintrodurre i suoi default (chatMode "automatic", niente rerank) su
 *     workspace gia' esistenti senza dirlo a nessuno.
 *
 * Uso:  cd server && node scripts/inabox-prepara-workspace.js
 *       cd server && node scripts/inabox-prepara-workspace.js --tutti
 *          (riallinea TUTTI gli workspace, non solo quello sincronizzato)
 */

process.env.NODE_ENV === "development"
  ? require("dotenv").config({ path: `.env.${process.env.NODE_ENV}` })
  : require("dotenv").config();

const config = require("../utils/inabox/config");
const { PREDEFINITI } = require("../utils/inabox/workspace");

const ok = (t) => console.log(`\x1b[32m[+]\x1b[0m ${t}`);
const info = (t) => console.log(`\x1b[90m[i]\x1b[0m ${t}`);

async function main() {
  const tutti = process.argv.includes("--tutti");
  const { Workspace } = require("../models/workspace");
  const slug = config.WORKSPACE_SINCRONIZZATO;

  const bersagli = tutti
    ? await Workspace.where()
    : [await Workspace.get({ slug })].filter(Boolean);

  if (!tutti && bersagli.length === 0) {
    const nome = slug.charAt(0).toUpperCase() + slug.slice(1).replace(/-/g, " ");
    const { workspace, message } = await Workspace.new(nome);
    if (!workspace) throw new Error(`Creazione fallita: ${message}`);
    // Lo slug generato da `new` potrebbe non coincidere con quello richiesto
    // (slugify, collisioni): lo si riallinea, altrimenti la sincronizzazione
    // cercherebbe uno workspace che non trova.
    if (workspace.slug !== slug) {
      await Workspace.update(workspace.id, {});
      info(`lo slug generato e' "${workspace.slug}", non "${slug}".`);
      info(`Aggiorna server/.env:  INABOX_WORKSPACE="${workspace.slug}"`);
    }
    ok(`workspace "${workspace.name}" creato (${workspace.slug}).`);
    bersagli.push(workspace);
  }

  for (const workspace of bersagli) {
    const differenze = Object.entries(PREDEFINITI).filter(
      ([chiave, valore]) => workspace[chiave] !== valore
    );

    if (differenze.length === 0) {
      info(`${workspace.slug}: gia' allineato.`);
      continue;
    }

    const { message } = await Workspace.update(workspace.id, PREDEFINITI);
    if (message) throw new Error(`${workspace.slug}: ${message}`);

    ok(`${workspace.slug}: allineato ai default INABOX`);
    for (const [chiave, valore] of differenze) {
      const prima = workspace[chiave];
      const mostra = (v) =>
        typeof v === "string" && v.length > 45 ? `${v.slice(0, 45)}...` : String(v);
      console.log(`      ${chiave}: ${mostra(prima)}  ->  ${mostra(valore)}`);
    }
  }

  console.log("");
  info("Ora: node scripts/inabox-sincronizza.js");
}

main()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(`\x1b[31m[x]\x1b[0m ${e.message}`);
    process.exit(1);
  });
