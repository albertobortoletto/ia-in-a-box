#!/usr/bin/env bash
# ===========================================================================
# 4/4  CONFIGURAZIONE: segreti, cartelle, workspace, marchio
# ===========================================================================
# Va eseguito PRIMA di 02_scarica_modelli.sh (che legge server/.env).
# L'ordine dei numeri segue quello logico di lettura, non quello di esecuzione:
#   00 prepara  ->  01 installa  ->  03 configura  ->  02 scarica  ->  avvia
#
# Uso:  ./scripts/03_configura.sh
# ===========================================================================
source "$(dirname "${BASH_SOURCE[0]}")/comune.sh"

titolo "4/4  configurazione"
esiste_app
serve openssl "e' gia' presente su macOS: se manca, qualcosa non va nel PATH"

MODELLO="$RADICE/config/inabox.env.esempio"
[ -f "$MODELLO" ] || muori "manca $MODELLO"

# --- segreti ---------------------------------------------------------------
# Tre segreti distinti, generati su QUESTA macchina. Non vanno mai copiati da
# un cliente all'altro: firmano i token di sessione e cifrano le chiavi salvate
# nel database. Due clienti con lo stesso JWT_SECRET sono un incidente che
# aspetta di succedere.
if [ -f "$SERVER/.env" ] && grep -qE '^\s*JWT_SECRET="[^"]+"' "$SERVER/.env"; then
  avviso "server/.env esiste gia' e contiene i segreti: NON lo tocco."
  avviso "Per rigenerarlo da zero:  rm $SERVER/.env  e rilancia."
else
  info "genero i segreti e scrivo server/.env"
  JWT="$(openssl rand -hex 32)"
  KEY="$(openssl rand -hex 32)"
  SALT="$(openssl rand -hex 32)"

  # STORAGE_DIR deve essere <app>/server/storage: non e' una preferenza, e'
  # un vincolo di AnythingLLM (percorso del database scritto in schema.prisma,
  # e cartella di scambio del collector ricavata da STORAGE_DIR/../../).
  # Il commento esteso e' in config/inabox.env.esempio.
  STORAGE="$SERVER/storage"

  sed \
    -e "s|^JWT_SECRET=.*|JWT_SECRET=\"$JWT\"|" \
    -e "s|^SIG_KEY=.*|SIG_KEY=\"$KEY\"|" \
    -e "s|^SIG_SALT=.*|SIG_SALT=\"$SALT\"|" \
    -e "s|^STORAGE_DIR=.*|STORAGE_DIR=\"$STORAGE\"|" \
    "$MODELLO" > "$SERVER/.env"

  chmod 600 "$SERVER/.env"
  ok "server/.env scritto (permessi 600: leggibile solo dall'utente del servizio)"
fi

# --- cartella dei dati -----------------------------------------------------
STORAGE="$(leggi_env STORAGE_DIR "$SERVER/storage")"

# Controllo esplicito: se qualcuno l'ha spostata a mano, meglio saperlo adesso
# che scoprirlo quando il caricamento di un documento fallisce dal cliente.
if [ "$(cd "$STORAGE" 2>/dev/null && pwd -P)" != "$(cd "$SERVER/storage" 2>/dev/null && pwd -P)" ]; then
  avviso "STORAGE_DIR punta a \"$STORAGE\" invece che a \"$SERVER/storage\"."
  avviso "Il database finira' altrove e il caricamento documenti dall'interfaccia"
  avviso "smettera' di funzionare. Per usare un altro disco si usa un collegamento"
  avviso "simbolico: vedi config/inabox.env.esempio."
fi

mkdir -p "$STORAGE"/{models,assets,documents,direct-uploads,vector-cache,lancedb,tmp}
ok "cartella dati pronta: $STORAGE"

# --- controllo della cartella documenti ------------------------------------
DOCUMENTI="$(leggi_env INABOX_CARTELLA_DOCUMENTI)"
echo ""
if [ -z "$DOCUMENTI" ]; then
  avviso "INABOX_CARTELLA_DOCUMENTI non e' impostata: nessuna sincronizzazione automatica."
elif [ ! -d "$DOCUMENTI" ]; then
  avviso "La cartella \"$DOCUMENTI\" non esiste o non e' montata."
  avviso "Se e' un volume di rete: Finder > Vai > Connessione al server,"
  avviso "e poi rendilo permanente (vedi docs/INSTALLAZIONE_MAC_MINI.md)."
else
  QUANTI="$(find "$DOCUMENTI" -type f 2>/dev/null | head -5000 | wc -l | tr -d ' ')"
  ok "cartella documenti: $DOCUMENTI  (almeno $QUANTI file)"
fi

# --- workspace e marchio ---------------------------------------------------
echo ""
info "preparo lo workspace aziendale"
( cd "$SERVER" && NODE_ENV=production node scripts/inabox-prepara-workspace.js )

info "applico il marchio"
( cd "$SERVER" && NODE_ENV=production node scripts/inabox-marchio.js )

echo ""
avviso "DA FARE A MANO, la prima volta che apri l'interfaccia:"
avviso "  1. crea l'utente amministratore;"
avviso "  2. Impostazioni > Sicurezza > attiva la modalita' multi-utente;"
avviso "  3. crea un utente per ogni dipendente."
avviso ""
avviso "Finche' la modalita' multi-utente non e' attiva NON esporre il servizio"
avviso "sulla rete dell'ufficio: chiunque leggerebbe tutti i documenti."
echo ""
info "Prossimo passo:  ./scripts/02_scarica_modelli.sh"
echo ""
