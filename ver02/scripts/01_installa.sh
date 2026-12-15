#!/usr/bin/env bash
# ===========================================================================
# 2/4  INSTALLAZIONE DELLE DIPENDENZE E COMPILAZIONE
# ===========================================================================
# E' il passo lungo: 15-25 minuti su un Mac mini, quasi tutti spesi a
# compilare i moduli nativi (onnxruntime, lancedb, sqlite).
#
# Uso:  ./scripts/01_installa.sh
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

titolo "2/4  dipendenze e compilazione"
esiste_app

serve node "brew install node"
serve yarn "npm install -g yarn"

# Su macOS servono gli strumenti da riga di comando di Xcode per compilare i
# moduli nativi. Senza, `yarn` fallisce a meta' con un errore su node-gyp che
# non dice cosa manca.
if [[ "$(uname)" == "Darwin" ]]; then
  xcode-select -p >/dev/null 2>&1 || muori "Mancano gli strumenti di sviluppo.  ->  xcode-select --install"
fi

echo ""
info "1/5  dipendenze del server  (la piu' lunga: moduli nativi)"
( cd "$SERVER" && yarn install --production=false )

info "2/5  dipendenze del collector"
( cd "$COLLECTOR" && yarn install --production=false )

info "3/5  dipendenze del frontend"
( cd "$FRONTEND" && yarn install --production=false )

info "4/5  database  (Prisma: generazione client e migrazioni)"
( cd "$SERVER" && npx prisma generate --schema=./prisma/schema.prisma )
( cd "$SERVER" && npx prisma migrate deploy --schema=./prisma/schema.prisma )

info "5/5  compilazione del frontend"
( cd "$FRONTEND" && yarn build )

# In produzione il server serve il frontend gia' compilato dalla stessa porta:
# una sola porta da aprire sul firewall, e nessun problema di CORS.
rm -rf "$SERVER/public"
cp -R "$FRONTEND/dist" "$SERVER/public"
ok "frontend compilato e copiato in server/public"

mkdir -p "$LOG"

echo ""
info "Prossimo passo:  ./scripts/02_scarica_modelli.sh   (serve internet)"
echo ""
