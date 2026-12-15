#!/usr/bin/env bash
# ===========================================================================
# 3/4  SCARICAMENTO DEI MODELLI  -  L'UNICO PASSO CHE USA INTERNET
# ===========================================================================
# Dopo questo, la macchina puo' essere scollegata dalla rete per sempre.
#
# Scarica tre cose:
#   - il modello di embedding  (~470 MB)
#   - il modello di reranking  (~280 MB)
#   - il modello linguistico via Ollama  (4-20 GB secondo la scelta)
#
# Uso:  ./scripts/02_scarica_modelli.sh
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

titolo "3/4  scaricamento dei modelli  (richiede internet)"
esiste_app
[ -f "$SERVER/.env" ] || muori "server/.env non esiste.  ->  ./scripts/03_configura.sh prima di questo"

# --- embedding e reranking -------------------------------------------------
info "modelli di ricerca (embedding + reranking)"
( cd "$SERVER" && NODE_ENV=production node scripts/inabox-scarica-modelli.js )

# --- modello linguistico ---------------------------------------------------
MODELLO_LLM="$(leggi_env OLLAMA_MODEL_PREF)"
PROVIDER="$(leggi_env LLM_PROVIDER ollama)"

if [ "$PROVIDER" = "ollama" ]; then
  echo ""
  if ! command -v ollama >/dev/null 2>&1; then
    avviso "Ollama non e' installato su questa macchina."
    avviso "  brew install ollama  &&  brew services start ollama"
    avviso ""
    avviso "IMPORTANTE: Ollama va installato NATIVAMENTE su macOS, non in Docker."
    avviso "Docker su Mac non accede alla GPU (Metal): in container lo stesso"
    avviso "modello va da 5 a 10 volte piu' piano. Non e' un dettaglio."
    exit 1
  fi

  [ -n "$MODELLO_LLM" ] || muori "OLLAMA_MODEL_PREF non e' impostato in server/.env"

  info "modello linguistico: $MODELLO_LLM"
  ollama pull "$MODELLO_LLM"
  ok "modello linguistico pronto"

  echo ""
  info "modelli presenti in Ollama:"
  ollama list
else
  avviso "LLM_PROVIDER=\"$PROVIDER\": scarica il modello con gli strumenti di quel motore."
fi

echo ""
info "Verifica che tutto sia in locale:  ./scripts/verifica_offline.sh"
info "Prossimo passo:  ./scripts/avvia.sh"
echo ""
