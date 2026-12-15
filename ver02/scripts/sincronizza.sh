#!/usr/bin/env bash
# ===========================================================================
# SINCRONIZZAZIONE DELLA CARTELLA AZIENDALE
# ===========================================================================
# Uso:  ./scripts/sincronizza.sh             solo i file nuovi o modificati
#       ./scripts/sincronizza.sh --simula    mostra cosa farebbe, non scrive
#       ./scripts/sincronizza.sh --forza     reindicizza tutto da capo
#
# Da pianificare ogni notte con launchd: config/com.inabox.sincronizza.plist
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

esiste_app

# Il collector deve essere acceso: e' lui che converte i documenti in testo.
curl -sf http://localhost:8888 >/dev/null 2>&1 || muori "Il collector non risponde.  ->  ./scripts/avvia.sh"

( cd "$SERVER" && NODE_ENV=production node scripts/inabox-sincronizza.js "$@" )
