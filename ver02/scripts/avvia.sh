#!/usr/bin/env bash
# ===========================================================================
# AVVIO DEI DUE PROCESSI
# ===========================================================================
# INABOX e' fatto di due processi Node:
#   server     l'API, la chat, il database, l'indice vettoriale, il frontend
#   collector  la conversione dei documenti (PDF, Word, Excel...) in testo
#
# Sono separati perche' la conversione di un PDF da 300 pagine non deve
# bloccare le risposte di chi sta chattando.
#
# Per l'avvio automatico all'accensione del Mac si usa launchd, non questo
# script: vedi config/com.inabox.*.plist e docs/INSTALLAZIONE_MAC_MINI.md.
#
# Uso:  ./scripts/avvia.sh
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

esiste_app
mkdir -p "$LOG"

gia_attivo() {
  local pid_file="$LOG/$1.pid"
  [ -f "$pid_file" ] && kill -0 "$(cat "$pid_file")" 2>/dev/null
}

avvia() {
  local nome="$1" cartella="$2"
  if gia_attivo "$nome"; then
    info "$nome gia' attivo (pid $(cat "$LOG/$nome.pid"))"
    return
  fi
  ( cd "$cartella" && NODE_ENV=production nohup node index.js >> "$LOG/$nome.log" 2>&1 & echo $! > "$LOG/$nome.pid" )
  ok "$nome avviato (pid $(cat "$LOG/$nome.pid"))  ->  $LOG/$nome.log"
}

titolo "avvio"

# Il collector per primo: il server all'avvio gli chiede quali formati accetta.
avvia collector "$COLLECTOR"
avvia server "$SERVER"

PORTA="$(leggi_env SERVER_PORT 3001)"
echo ""
info "il server impiega 20-40 secondi a caricare i modelli."
info "Interfaccia:  http://localhost:$PORTA"
info "Log in tempo reale:  tail -f $LOG/server.log"
echo ""
