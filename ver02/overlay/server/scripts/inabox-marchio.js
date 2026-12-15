#!/usr/bin/env node
/**
 * MARCHIO E TESTI DELL'INTERFACCIA
 * ================================
 * Applica il marchio INABOX usando i meccanismi che AnythingLLM gia' espone
 * (logo personalizzato, nome applicazione, titolo pagina, messaggi suggeriti),
 * invece di sostituire file grafici dentro i sorgenti.
 *
 * E' una scelta deliberata: un logo caricato in questo modo sopravvive a
 * qualsiasi aggiornamento di AnythingLLM, mentre un file sovrascritto in
 * frontend/src/media/ va risovrascritto ogni volta - e prima o poi qualcuno
 * se ne dimentica e il cliente vede il marchio di un'altra azienda.
 *
 * Uso:  cd server && node scripts/inabox-marchio.js
 */

process.env.NODE_ENV === "development"
  ? require("dotenv").config({ path: `.env.${process.env.NODE_ENV}` })
  : require("dotenv").config();

const fs = require("fs");
const path = require("path");
const config = require("../utils/inabox/config");

const LOGO = "inabox-logo.jpeg";

const ok = (t) => console.log(`\x1b[32m[+]\x1b[0m ${t}`);
const avviso = (t) => console.log(`\x1b[33m[!]\x1b[0m ${t}`);

/**
 * I messaggi suggeriti sulla schermata vuota.
 * Non sono decorazione: sono la prima cosa che un dipendente legge, e il modo
 * piu' economico per insegnargli COME si fanno le domande a questo sistema
 * (specifiche, su documenti che esistono) senza un corso.
 */
const SUGGERIMENTI = [
  {
    heading: "Cerca un documento",
    message: "Qual e' la procedura da seguire per aprire un cantiere?",
  },
  {
    heading: "Estrai un dato",
    message: "Quanto costa la manutenzione annuale secondo il listino piu' recente?",
  },
  {
    heading: "Confronta",
    message: "Quali differenze ci sono fra il contratto tipo e quello firmato con il cliente?",
  },
  {
    heading: "Riassumi",
    message: "Riassumi i punti decisi nell'ultimo verbale di riunione tecnica.",
  },
];

async function main() {
  const { SystemSettings } = require("../models/systemSettings");
  const { Workspace } = require("../models/workspace");
  const { WorkspaceSuggestedMessages } = require("../models/workspacesSuggestedMessages");

  // --- logo ---------------------------------------------------------------
  const cartellaAsset = process.env.STORAGE_DIR
    ? path.join(process.env.STORAGE_DIR, "assets")
    : path.join(__dirname, "../storage/assets");
  const percorsoLogo = path.join(cartellaAsset, LOGO);

  if (fs.existsSync(percorsoLogo)) {
    await SystemSettings._updateSettings({ logo_filename: LOGO });
    ok(`logo impostato: ${percorsoLogo}`);
  } else {
    avviso(`logo non trovato in ${percorsoLogo}: resta quello di AnythingLLM.`);
    avviso("Copia li' il logo del cliente (jpeg o png) e rilancia questo script.");
  }

  // --- nomi e titoli ------------------------------------------------------
  await SystemSettings._updateSettings({
    custom_app_name: "INABOX",
    meta_page_title: "INABOX - Assistente documentale aziendale",
    // Se un'azienda non ha un indirizzo di assistenza, il link "contatta il
    // supporto" porta a una pagina di Mintplex Labs: meglio vuoto.
    support_email: process.env.INABOX_EMAIL_ASSISTENZA || "",
    footer_data: "[]",
  });
  ok("nome applicazione, titolo pagina e piè di pagina impostati");

  // --- messaggi suggeriti -------------------------------------------------
  const slug = config.WORKSPACE_SINCRONIZZATO;
  const workspace = await Workspace.get({ slug });
  if (workspace) {
    await WorkspaceSuggestedMessages.saveAll(SUGGERIMENTI, slug);
    ok(`${SUGGERIMENTI.length} messaggi suggeriti impostati su "${slug}"`);
  } else {
    avviso(`lo workspace "${slug}" non esiste ancora: messaggi suggeriti saltati.`);
    avviso("Esegui prima: node scripts/inabox-prepara-workspace.js");
  }

  console.log("");
}

main()
  .then(() => process.exit(0))
  .catch((e) => {
    console.error(`\x1b[31m[x]\x1b[0m ${e.message}`);
    process.exit(1);
  });
