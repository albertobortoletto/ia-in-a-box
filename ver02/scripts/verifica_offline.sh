#!/usr/bin/env bash
# ===========================================================================
# VERIFICA DELL'ISOLAMENTO
# ===========================================================================
# Controlla che INABOX non stia parlando con nessuno fuori dalla macchina.
#
# Non e' un adempimento formale: e' il documento che si mostra al cliente
# (o al suo consulente privacy) quando chiede "come faccio a fidarmi?".
# Va rieseguito dopo OGNI aggiornamento di AnythingLLM, perche' una versione
# nuova puo' introdurre una chiamata in uscita che prima non c'era.
#
# Uso:  ./scripts/verifica_offline.sh
#       ./scripts/verifica_offline.sh | tee collaudo-$(date +%F).txt
#
# Esce con 0 se non ci sono rilievi, altrimenti con il numero di rilievi:
# si puo' incatenare in uno script di collaudo.
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

esiste_app
titolo "verifica dell'isolamento"

PROBLEMI=0
segnala() { errore "$*"; PROBLEMI=$((PROBLEMI + 1)); }

# --- 1. configurazione -----------------------------------------------------
echo ""
echo "  1. CONFIGURAZIONE"
OFFLINE="$(leggi_env INABOX_OFFLINE true)"
[ "$OFFLINE" = "true" ] && ok "  INABOX_OFFLINE=true" || segnala "  INABOX_OFFLINE=\"$OFFLINE\": le uscite di rete NON sono bloccate"

TELEMETRIA="$(leggi_env DISABLE_TELEMETRY true)"
[ "$TELEMETRIA" = "true" ] && ok "  DISABLE_TELEMETRY=true" || segnala "  DISABLE_TELEMETRY=\"$TELEMETRIA\""

PROVIDER="$(leggi_env LLM_PROVIDER ollama)"
case "$PROVIDER" in
  ollama|omlx|lmstudio|localai|koboldcpp|textgenwebui)
    ok "  LLM_PROVIDER=$PROVIDER  (motore locale)" ;;
  generic-openai)
    BASE="$(leggi_env GENERIC_OPEN_AI_BASE_PATH)"
    case "$BASE" in
      *localhost*|*127.0.0.1*|*0.0.0.0*) ok "  LLM_PROVIDER=generic-openai su $BASE (locale)" ;;
      *) segnala "  LLM_PROVIDER=generic-openai punta a $BASE: le domande escono dalla rete" ;;
    esac ;;
  *)
    segnala "  LLM_PROVIDER=$PROVIDER NON e' un motore locale: domande e brani di documento escono" ;;
esac

EMBEDDER="$(leggi_env EMBEDDING_ENGINE native)"
[ "$EMBEDDER" = "native" ] && ok "  EMBEDDING_ENGINE=native  (nel processo, su questa macchina)" \
                           || segnala "  EMBEDDING_ENGINE=$EMBEDDER: il testo dei documenti esce per essere vettorizzato"

VETTORI="$(leggi_env VECTOR_DB lancedb)"
[ "$VETTORI" = "lancedb" ] && ok "  VECTOR_DB=lancedb  (file su disco)" \
                           || avviso "  VECTOR_DB=$VETTORI: verifica che sia una istanza in rete locale"

# --- 2. modelli su disco ---------------------------------------------------
echo ""
echo "  2. MODELLI PRESENTI IN LOCALE"
STORAGE="$(leggi_env STORAGE_DIR "$SERVER/storage")"
for MODELLO in "$(leggi_env EMBEDDING_MODEL_PREF MintplexLabs/multilingual-e5-small)" \
               "$(leggi_env INABOX_RERANK_MODEL Xenova/bge-reranker-base)"; do
  CARTELLA="$STORAGE/models/$MODELLO"
  if [ -d "$CARTELLA" ] && [ -n "$(find "$CARTELLA" -name '*.onnx' -print -quit 2>/dev/null)" ]; then
    ok "  $MODELLO  ($(du -sh "$CARTELLA" 2>/dev/null | cut -f1))"
  else
    segnala "  $MODELLO NON e' su disco: al primo uso verra' cercato online"
  fi
done

if [ "$PROVIDER" = "ollama" ] && command -v ollama >/dev/null 2>&1; then
  MODELLO_LLM="$(leggi_env OLLAMA_MODEL_PREF)"
  if ollama list 2>/dev/null | grep -q "${MODELLO_LLM%%:*}"; then
    ok "  $MODELLO_LLM  (Ollama)"
  else
    segnala "  $MODELLO_LLM non risulta scaricato in Ollama"
  fi
fi

# --- 3. connessioni aperte ora ---------------------------------------------
echo ""
echo "  3. CONNESSIONI APERTE DAI PROCESSI INABOX"
PIDS=""
for nome in server collector; do
  [ -f "$LOG/$nome.pid" ] && PIDS="$PIDS -p $(cat "$LOG/$nome.pid")"
done

if [ -z "$PIDS" ]; then
  avviso "  i processi non sono attivi: avviali e rilancia questa verifica,"
  avviso "  dopo aver fatto almeno una domanda dall'interfaccia."
else
  # Tutto cio' che non e' loopback o rete privata e' una connessione verso
  # l'esterno e va spiegata.
  ESTERNE="$(lsof -nP -i -a $PIDS 2>/dev/null \
    | grep ESTABLISHED \
    | grep -vE '127\.0\.0\.1|\[::1\]|localhost|->10\.|->192\.168\.|->172\.(1[6-9]|2[0-9]|3[01])\.' \
    || true)"
  if [ -z "$ESTERNE" ]; then
    ok "  nessuna connessione verso l'esterno"
  else
    segnala "  connessioni verso l'esterno:"
    echo "$ESTERNE" | sed 's/^/        /'
  fi
fi

# --- 4. indirizzi esterni rimasti nel codice attivo ------------------------
echo ""
echo "  4. INDIRIZZI ESTERNI NEL CODICE (controllo a vista)"
# Questi sono i quattro punti da cui AnythingLLM esce di sua iniziativa.
# Le modifiche INABOX li spengono: qui si verifica che le modifiche ci siano
# ancora, cosa che dopo un aggiornamento non e' scontata.
controlla_modifica() {
  local etichetta="$1" file="$2" spia="$3"
  if grep -q "$spia" "$APP/$file" 2>/dev/null; then
    ok "  $etichetta"
  else
    segnala "  $etichetta: la modifica INABOX NON c'e' piu' in $file"
  fi
}
controlla_modifica "listino prezzi models.dev  spento" \
  "server/utils/helpers/modelPricing/index.js" "INABOX"
controlla_modifica "telemetria PostHog         spenta" \
  "server/models/telemetry.js" "inabox/config"
controlla_modifica "Community Hub              spento" \
  "server/endpoints/communityHub.js" "INABOX"
controlla_modifica "download modelli HF        bloccato (embedding)" \
  "server/utils/EmbeddingEngines/native/index.js" "bloccaTransformers"
controlla_modifica "download modelli HF        bloccato (reranker)" \
  "server/utils/EmbeddingRerankers/native/index.js" "bloccaTransformers"

# --- esito -----------------------------------------------------------------
echo ""
printf '%.0s-' {1..78}; echo ""
if [ "$PROBLEMI" -eq 0 ]; then
  ok "ISOLAMENTO VERIFICATO: nessun rilievo."
  echo ""
  info "La prova definitiva resta una sola: stacca il cavo di rete (lasciando"
  info "il solo collegamento alla LAN dell'ufficio) e fai una domanda."
else
  errore "$PROBLEMI rilievi: NON consegnare la macchina cosi'."
fi
printf '%.0s-' {1..78}; echo ""
echo ""
exit "$PROBLEMI"
