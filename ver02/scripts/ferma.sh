#!/usr/bin/env bash
# ===========================================================================
# ARRESTO
# ===========================================================================
# Ferma solo i processi avviati da avvia.sh, identificati per pid.
# NON usa `pkill node`: su una macchina che fa anche altro spegnerebbe
# processi che non sono nostri.
#
# Uso:  ./scripts/ferma.sh
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

titolo "arresto"

for nome in server collector; do
  PID_FILE="$LOG/$nome.pid"
  if [ ! -f "$PID_FILE" ]; then
    info "$nome: nessun pid registrato"
    continue
  fi
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    # Gli si lasciano 10 secondi per chiudere le connessioni aperte; una
    # richiesta interrotta a meta' lascia file temporanei nel collector.
    for _ in {1..10}; do kill -0 "$PID" 2>/dev/null || break; sleep 1; done
    kill -0 "$PID" 2>/dev/null && { avviso "$nome non si e' fermato: lo forzo"; kill -9 "$PID"; }
    ok "$nome fermato (pid $PID)"
  else
    info "$nome: non era attivo"
  fi
  rm -f "$PID_FILE"
done
echo ""
