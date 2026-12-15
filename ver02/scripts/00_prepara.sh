#!/usr/bin/env bash
# ===========================================================================
# 1/4  COSTRUZIONE DELL'ALBERO APPLICATIVO
# ===========================================================================
# Prende i sorgenti di AnythingLLM, ci copia sopra i file INABOX e applica le
# 19 modifiche dichiarate in patch/patches.js.
#
# Uso:  ./scripts/00_prepara.sh [percorso-sorgenti-anythingllm]
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

SORGENTE="${1:-$RADICE/../anything-llm-master/anything-llm-master}"

titolo "1/4  costruzione dell'albero applicativo"

serve node "installa Node 18+  (brew install node)"

VERSIONE_NODE="$(node -p 'process.versions.node.split(".")[0]')"
[ "$VERSIONE_NODE" -ge 18 ] || muori "Node $VERSIONE_NODE e' troppo vecchio: serve la 18 o superiore."

[ -d "$SORGENTE" ] || muori "Sorgenti di AnythingLLM non trovati in: $SORGENTE
    Passa il percorso giusto:  ./scripts/00_prepara.sh /percorso/a/anything-llm"

info "sorgenti:     $SORGENTE"
info "destinazione: $APP"
echo ""

# Se l'albero esiste gia', si conserva la configurazione prima di ricostruirlo:
# e' il caso di un aggiornamento, e perdere il .env significa perdere i segreti
# (cioe' invalidare tutte le sessioni e le chiavi cifrate nel database).
if [ -f "$SERVER/.env" ]; then
  SALVATAGGIO="$RADICE/config/.env.salvato.$(date +%Y%m%d-%H%M%S)"
  cp "$SERVER/.env" "$SALVATAGGIO"
  avviso "configurazione esistente salvata in: $SALVATAGGIO"
fi

node "$RADICE/patch/applica.js" --sorgente "$SORGENTE" --destinazione "$APP"

# Il .env va rimesso dov'era: la copia dei sorgenti non lo contiene, e
# 03_configura.sh lo riscriverebbe da zero con segreti nuovi.
if [ -n "${SALVATAGGIO:-}" ] && [ -f "$SALVATAGGIO" ]; then
  cp "$SALVATAGGIO" "$SERVER/.env"
  ok "configurazione ripristinata"
fi

# Il frontend in produzione parla con l'API sulla stessa origine.
echo "VITE_API_BASE='/api'" > "$FRONTEND/.env"
ok "frontend configurato per la produzione (VITE_API_BASE=/api)"

echo ""
info "Prossimo passo:  ./scripts/01_installa.sh"
echo ""
