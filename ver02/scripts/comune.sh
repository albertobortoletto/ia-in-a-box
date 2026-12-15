#!/usr/bin/env bash
# ===========================================================================
# FUNZIONI CONDIVISE DA TUTTI GLI SCRIPT INABOX
# ===========================================================================
# Non si esegue da solo: viene incluso con `source`.

set -euo pipefail

# La radice di ver02 e le cartelle che contano.
RADICE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP="${INABOX_APP:-$RADICE/app}"
SERVER="$APP/server"
COLLECTOR="$APP/collector"
FRONTEND="$APP/frontend"
LOG="${INABOX_LOG:-$RADICE/log}"

VERDE='\033[32m'; GIALLO='\033[33m'; ROSSO='\033[31m'; GRIGIO='\033[90m'; FINE='\033[0m'

ok()      { printf "${VERDE}[+]${FINE} %s\n" "$*"; }
info()    { printf "${GRIGIO}[i]${FINE} %s\n" "$*"; }
avviso()  { printf "${GIALLO}[!]${FINE} %s\n" "$*"; }
errore()  { printf "${ROSSO}[x]${FINE} %s\n" "$*" >&2; }
muori()   { errore "$*"; exit 1; }

titolo() {
  echo ""
  printf '%.0s=' {1..78}; echo ""
  echo "  INABOX  |  $*"
  printf '%.0s=' {1..78}; echo ""
}

# Verifica che un comando esista, con l'istruzione per installarlo.
serve() {
  local comando="$1" come="$2"
  command -v "$comando" >/dev/null 2>&1 || muori "\"$comando\" non e' installato.  ->  $come"
}

# Legge una variabile da app/server/.env senza caricare tutto il file
# (che contiene segreti e valori con spazi).
leggi_env() {
  local chiave="$1" predefinito="${2:-}"
  [ -f "$SERVER/.env" ] || { echo "$predefinito"; return; }
  local valore
  valore="$(grep -E "^\s*${chiave}=" "$SERVER/.env" | tail -1 | cut -d= -f2- | sed 's/^["'"'"']//; s/["'"'"']$//')"
  echo "${valore:-$predefinito}"
}

esiste_app() {
  [ -f "$SERVER/index.js" ] || muori "L'albero applicativo non esiste ancora.  ->  ./scripts/00_prepara.sh"
}
