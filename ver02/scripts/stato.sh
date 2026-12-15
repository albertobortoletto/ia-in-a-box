#!/usr/bin/env bash
# ===========================================================================
# STATO DEI SERVIZI
# ===========================================================================
# La prima cosa da lanciare quando il cliente dice "non funziona".
#
# Uso:  ./scripts/stato.sh
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

titolo "stato"

PORTA="$(leggi_env SERVER_PORT 3001)"
PROVIDER="$(leggi_env LLM_PROVIDER ollama)"
OLLAMA_URL="$(leggi_env OLLAMA_BASE_PATH http://127.0.0.1:11434)"
DOCUMENTI="$(leggi_env INABOX_CARTELLA_DOCUMENTI)"
STORAGE="$(leggi_env STORAGE_DIR)"

verifica() {
  local etichetta="$1" comando="$2"
  if eval "$comando" >/dev/null 2>&1; then
    printf "  %-30s ${VERDE}OK${FINE}\n" "$etichetta"
    return 0
  fi
  printf "  %-30s ${ROSSO}NON RISPONDE${FINE}\n" "$etichetta"
  return 1
}

echo ""
echo "  PROCESSI"
for nome in server collector; do
  PID_FILE="$LOG/$nome.pid"
  if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
    printf "  %-30s ${VERDE}attivo${FINE}  (pid %s)\n" "  $nome" "$(cat "$PID_FILE")"
  else
    printf "  %-30s ${ROSSO}fermo${FINE}\n" "  $nome"
  fi
done

echo ""
echo "  SERVIZI"
verifica "  API ($PORTA)" "curl -sf http://localhost:$PORTA/api/ping" || true
verifica "  collector (8888)" "curl -sf http://localhost:8888" || true
[ "$PROVIDER" = "ollama" ] && { verifica "  Ollama" "curl -sf $OLLAMA_URL/api/tags" || true; }

echo ""
echo "  DATI"
if [ -n "$DOCUMENTI" ] && [ -d "$DOCUMENTI" ]; then
  printf "  %-30s ${VERDE}montata${FINE}  %s\n" "  cartella documenti" "$DOCUMENTI"
else
  printf "  %-30s ${ROSSO}ASSENTE${FINE}   %s\n" "  cartella documenti" "${DOCUMENTI:-(non configurata)}"
fi
if [ -n "$STORAGE" ] && [ -d "$STORAGE" ]; then
  printf "  %-30s %s\n" "  spazio su disco" "$(df -h "$STORAGE" | tail -1 | awk '{print $4" liberi su "$2}')"
fi
STATO_SYNC="${STORAGE:-$SERVER/storage}/inabox-sync.json"
if [ -f "$STATO_SYNC" ]; then
  QUANTI="$(node -e "const s=require('$STATO_SYNC');console.log(Object.keys(s.documenti||{}).length)" 2>/dev/null || echo '?')"
  printf "  %-30s %s documenti\n" "  ultima sincronizzazione" "$QUANTI"
fi

echo ""
echo "  RISERVATEZZA"
printf "  %-30s %s\n" "  modalita' offline" "$(leggi_env INABOX_OFFLINE true)"
printf "  %-30s %s\n" "  telemetria" "$(leggi_env DISABLE_TELEMETRY true) (disattivata)"
printf "  %-30s %s\n" "  soglia anti-allucinazione" "$(leggi_env INABOX_SOGLIA_RERANK 0.1)"

echo ""
info "log:  tail -f $LOG/server.log"
echo ""
