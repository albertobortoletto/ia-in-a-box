#!/usr/bin/env bash
# ===========================================================================
# AGGIORNAMENTO A UNA NUOVA VERSIONE DI ANYTHINGLLM
# ===========================================================================
# E' il momento in cui la scelta di NON forkare i sorgenti si ripaga.
#
# Procedura:
#   1. si verifica che le 19 modifiche INABOX si applichino ancora ai sorgenti
#      NUOVI, SENZA toccare l'installazione esistente;
#   2. se anche una sola non si applica, ci si ferma: significa che a monte e'
#      cambiata proprio quella riga e va riletta;
#   3. solo se tutto combacia si ricostruisce.
#
# Dati e configurazione (STORAGE_DIR e server/.env) non vengono toccati.
#
# Uso:  ./scripts/aggiorna.sh /percorso/ai/sorgenti/anything-llm-nuovo
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

SORGENTE="${1:-}"
[ -n "$SORGENTE" ] || muori "Uso: ./scripts/aggiorna.sh /percorso/ai/sorgenti/anything-llm"
[ -d "$SORGENTE" ] || muori "Sorgenti non trovati: $SORGENTE"

titolo "aggiornamento"

VECCHIA="$(node -p "try{require('$APP/package.json').version}catch(e){'?'}" 2>/dev/null || echo '?')"
NUOVA="$(node -p "try{require('$SORGENTE/package.json').version}catch(e){'?'}" 2>/dev/null || echo '?')"
info "versione attuale: $VECCHIA"
info "versione nuova:   $NUOVA"
echo ""

# --- 1. prova a secco ------------------------------------------------------
info "verifico che le modifiche INABOX si applichino ancora..."
if ! node "$RADICE/patch/applica.js" --verifica --sorgente "$SORGENTE"; then
  echo ""
  errore "AGGIORNAMENTO INTERROTTO. L'installazione attuale non e' stata toccata."
  errore "Leggi i file segnalati qui sopra nei sorgenti nuovi e aggiorna le ancore"
  errore "in patch/patches.js. Poi rilancia questo script."
  exit 1
fi

# --- 2. copia di sicurezza -------------------------------------------------
STORAGE="$(leggi_env STORAGE_DIR "$SERVER/storage")"
COPIA="$RADICE/backup/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$COPIA"
cp "$SERVER/.env" "$COPIA/.env" 2>/dev/null || true
if [ -f "$STORAGE/anythingllm.db" ]; then
  cp "$STORAGE/anythingllm.db" "$COPIA/anythingllm.db"
  ok "copia di sicurezza di configurazione e database: $COPIA"
else
  avviso "database non trovato in $STORAGE: copiata solo la configurazione"
fi

# --- 3. ricostruzione ------------------------------------------------------
echo ""
"$RADICE/scripts/ferma.sh"
"$RADICE/scripts/00_prepara.sh" "$SORGENTE"
"$RADICE/scripts/01_installa.sh"

# I default INABOX vanno riapplicati: un aggiornamento puo' reintrodurre i
# default di AnythingLLM sugli workspace esistenti senza dirlo a nessuno.
( cd "$SERVER" && NODE_ENV=production node scripts/inabox-prepara-workspace.js --tutti )
( cd "$SERVER" && NODE_ENV=production node scripts/inabox-marchio.js )

"$RADICE/scripts/avvia.sh"

echo ""
avviso "SUBITO DOPO, senza saltarlo:"
avviso "  ./scripts/verifica_offline.sh"
avviso "Una versione nuova puo' aver introdotto una chiamata in uscita che prima"
avviso "non c'era, e le nostre modifiche coprono solo quelle che conosciamo."
echo ""
