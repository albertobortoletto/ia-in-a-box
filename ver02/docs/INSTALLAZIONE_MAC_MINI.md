# Installazione su Mac mini

Guida completa per portare INABOX da zero a funzionante in un ufficio.
Tempo: **2-3 ore**, di cui la maggior parte di attesa (compilazione e
scaricamento dei modelli).

---

## 0. Scelta della macchina

La velocità di risposta di un modello linguistico su Apple Silicon è governata
quasi solo dalla **banda di memoria**, non dal numero di core:

```
token/s  ≈  banda di memoria / byte letti per token
```

Per un modello **denso** i byte letti a ogni token sono l'intero modello
quantizzato. Per un modello **MoE** (Mixture of Experts) sono solo i parametri
*attivi*: un 30B-A3B occupa in memoria quanto un 30B ma genera alla velocità di
un 3B. È il motivo per cui, appena la RAM lo consente, il MoE è la scelta
giusta.

| RAM | Modello consigliato | Utenti in contemporanea | Note |
|---|---|---|---|
| 16 GB | `qwen3:4b` | 1-2 | minimo praticabile; sotto ai 16 GB non si va |
| 24 GB | `qwen3:8b` | 2-3 | **il punto di equilibrio per un ufficio piccolo** |
| 32 GB | `qwen3:14b` | 3-4 | qualità sensibilmente migliore sui documenti lunghi |
| 48-64 GB | `qwen3:30b-a3b` (MoE) | 5-8 | occupa ~18 GB ma risponde come un modello da 3B |

Le varianti **Pro** del chip hanno circa il doppio della banda di memoria delle
varianti base: a parità di RAM, raddoppiano i token al secondo. Se il budget
consente una sola scelta, **conviene la banda più della RAM**.

Il preventivo va fatto **misurando**, non stimando:

```bash
ollama run qwen3:8b --verbose "Riassumi in tre righe cosa fa un quadro elettrico industriale."
```

L'ultima riga stampa `eval rate: ... tokens/s`. Sotto i **10 token/s** la
lettura diventa fastidiosa; sopra i **20** nessuno si lamenta.

Oltre alla RAM del modello servono **6-8 GB** per macOS, il server Node,
l'embedder, il reranker e la cache dell'indice.

**Disco**: l'indice vettoriale pesa circa 4-6 KB per chunk (~1 GB ogni 200.000
chunk, cioè ~50.000 pagine). I documenti convertiti in testo pesano quanto gli
originali, più ~1 GB di modelli. Con un archivio grande si sposta
`app/server/storage` su un disco esterno **con un collegamento simbolico**
(vedi `config/inabox.env.esempio`): quel percorso non si cambia da `.env`.

---

## 1. Preparazione di macOS

### Utente di servizio

INABOX **non deve girare come l'utente di qualcuno**, e men che meno come root.
Se un giorno il servizio viene compromesso, un utente dedicato può leggere solo
i documenti aziendali, non tutto il Mac.

```bash
# Da un account amministratore
sudo dscl . -create /Users/inabox
sudo dscl . -create /Users/inabox UserShell /bin/bash
sudo dscl . -create /Users/inabox RealName "Servizio INABOX"
sudo dscl . -create /Users/inabox UniqueID 510          # un ID libero
sudo dscl . -create /Users/inabox PrimaryGroupID 20
sudo dscl . -create /Users/inabox NFSHomeDirectory /Users/inabox
sudo createhomedir -c -u inabox
```

### Impedire la sospensione

Un Mac mini in un armadio che va in stop di notte è un servizio che non
risponde la mattina — e la sincronizzazione notturna che non parte.

```bash
sudo pmset -a sleep 0 disksleep 0 displaysleep 10 autorestart 1 womp 1
```

`autorestart 1` lo riaccende dopo un'interruzione di corrente; `womp 1`
consente il risveglio da rete.

### Aggiornamenti automatici: solo di sicurezza

Un aggiornamento maggiore di macOS può riavviare la macchina in orario di
lavoro e, occasionalmente, rompere i moduli nativi di Node (che vanno
ricompilati).

*Impostazioni di Sistema > Generali > Aggiornamento Software > (i)*: lasciare
attivi solo **"Installa risposte di sicurezza e file di sistema"**.

### Strumenti di base

```bash
xcode-select --install          # compilatore: senza, `yarn` fallisce a metà
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install node yarn ollama
brew services start ollama
```

> **Ollama va installato nativamente, MAI in Docker.**
> Docker su macOS gira in una macchina virtuale Linux che non ha accesso a
> Metal: lo stesso modello va da 5 a 10 volte più piano. È l'errore singolo più
> costoso in questa installazione, ed è invisibile finché non si misura.

---

## 2. Montaggio della cartella di rete

I documenti stanno quasi sempre su un NAS o su un server dell'ufficio. Il
volume **deve essere montato prima che parta la sincronizzazione**, altrimenti
`inabox-sincronizza.js` vede una cartella vuota e — giustamente — toglie
dall'indice tutti i documenti.

Montaggio manuale, per provare (*Finder > Vai > Connessione al server*, oppure):

```bash
sudo mkdir -p /Volumes/Condivisi
mount_smbfs "//utente@nas.ufficio.local/Condivisi" /Volumes/Condivisi
```

Per renderlo permanente e automatico all'avvio, si usa `autofs` con le
credenziali nel portachiavi di sistema (non in chiaro in un file):

```bash
# 1. credenziali nel portachiavi di sistema
sudo security add-internet-password -a utente -s nas.ufficio.local \
  -r "smb " -w 'LA_PASSWORD' /Library/Keychains/System.keychain

# 2. mappa autofs
echo "/-  auto_inabox  -nosuid" | sudo tee -a /etc/auto_master
echo '/Volumes/Condivisi -fstype=smbfs,soft,noowners ://utente@nas.ufficio.local/Condivisi' \
  | sudo tee /etc/auto_inabox
sudo automount -vc
```

**Il modo giusto di dare i permessi**: l'utente `inabox` deve avere accesso in
**sola lettura**. INABOX non ha alcuna ragione di poter scrivere
nell'archivio del cliente, e un errore di programmazione che cancellasse
documenti aziendali non sarebbe un bug, sarebbe la fine del rapporto. Va
chiesto all'amministratore di rete un utente di dominio con permessi di sola
lettura, e usato quello.

Verifica che il montaggio regga il riavvio: **riavvia il Mac e ricontrolla**.

---

## 3. Installazione di INABOX

```bash
sudo -u inabox -i
mkdir -p ~/inabox && cd ~/inabox
# copia qui la cartella ver02/ e i sorgenti di AnythingLLM

cd ver02
./scripts/00_prepara.sh ~/inabox/anything-llm
./scripts/01_installa.sh          # 15-25 minuti
./scripts/03_configura.sh
```

Ora si modifica `app/server/.env` — almeno queste tre righe:

```bash
INABOX_CARTELLA_DOCUMENTI="/Volumes/Condivisi/Documenti"
OLLAMA_MODEL_PREF='qwen3:8b'
OLLAMA_MODEL_TOKEN_LIMIT=16384
```

`STORAGE_DIR` **non va toccato**: lo scrive `03_configura.sh` e deve puntare a
`app/server/storage`. Per usare un altro disco si sposta la cartella e si
lascia un collegamento simbolico — la spiegazione è dentro
`config/inabox.env.esempio`.

Poi, con la macchina ancora connessa a internet:

```bash
./scripts/02_scarica_modelli.sh   # ~1 GB + il modello linguistico
./scripts/verifica_offline.sh
./scripts/avvia.sh
```

Prima sincronizzazione — conviene guardare cosa farebbe, prima di farlo:

```bash
./scripts/sincronizza.sh --simula      # elenco, nessuna scrittura
./scripts/sincronizza.sh
```

Su un archivio di 2.000 documenti la prima indicizzazione dura **1-3 ore**.
Quelle successive, minuti: si reindicizza solo ciò che è cambiato.

---

## 4. Utenti e rete

Aprire `http://localhost:3001`:

1. creare l'utente amministratore;
2. **Impostazioni > Sicurezza > modalità multi-utente**: attivarla;
3. creare un utente per ogni dipendente (o usare gli inviti).

> Fino a questo momento il servizio risponde solo su `localhost`. **Non esporlo
> in rete prima del passo 2**: senza modalità multi-utente non c'è alcun
> controllo su chi legge cosa, wi-fi ospiti compreso.

### Firewall

```bash
sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setglobalstate on
sudo /usr/libexec/ApplicationFirewall/socketfilterfw --setstealthmode on
```

Il firewall di macOS ragiona per applicazione, non per porta: consente
l'accesso a `node` da tutta la rete. Se il cliente ha reti separate
(dipendenti / ospiti), il filtro va messo **sul suo router o switch**, non qui.
È una cosa da concordare con il suo amministratore di rete e da mettere per
iscritto.

### Indirizzo fisso e nome

Il Mac mini deve avere un **IP fisso** (riservato sul DHCP del cliente) e un
nome leggibile: i dipendenti non devono digitare un indirizzo numerico.

```bash
sudo scutil --set LocalHostName inabox
sudo scutil --set HostName inabox.local
```

I Mac raggiungeranno `http://inabox.local:3001` senza configurazione; per i PC
Windows va aggiunto un record sul DNS interno del cliente.

### HTTPS

Su una rete d'ufficio piatta, HTTP significa che le domande e le risposte
passano in chiaro sulla LAN. Se il cliente ha una CA interna, si genera un
certificato e si impostano `ENABLE_HTTPS=true`, `HTTPS_KEY_PATH`,
`HTTPS_CERT_PATH` in `server/.env`. In alternativa si mette un reverse proxy
(Caddy o nginx) davanti. **Va deciso con il cliente e messo a verbale**: se si
sceglie HTTP, deve essere una sua decisione consapevole, non una nostra
dimenticanza.

---

## 5. Avvio automatico

I tre file in `config/` vanno adattati (percorsi e `UserName`) e installati:

```bash
cd ver02/config
for f in com.inabox.server com.inabox.collector com.inabox.sincronizza; do
  sudo cp $f.plist /Library/LaunchDaemons/
  sudo chown root:wheel /Library/LaunchDaemons/$f.plist
  sudo chmod 644 /Library/LaunchDaemons/$f.plist
  sudo launchctl load -w /Library/LaunchDaemons/$f.plist
done
```

Verifica: `sudo launchctl list | grep inabox` e poi **riavvia il Mac** e
ricontrolla con `./scripts/stato.sh`. Un avvio automatico che non è stato
provato con un riavvio vero non è un avvio automatico.

---

## 6. Prima della consegna — lista di controllo

- [ ] `./scripts/verifica_offline.sh` → nessun rilievo
- [ ] `INABOX_SOGLIA_RERANK` **misurata** sui documenti del cliente
      (vedi [TARATURA_RETRIEVAL.md](TARATURA_RETRIEVAL.md)) — non lasciata al default
- [ ] 15-20 domande vere provate insieme a una persona dell'azienda,
      **di cui almeno 5 senza risposta in archivio**
- [ ] modalità multi-utente attiva, un utente per dipendente
- [ ] riavvio del Mac: servizi su, volume di rete montato, sincronizzazione pianificata
- [ ] `server/.env` con permessi 600, segreti generati su **questa** macchina
- [ ] copia di sicurezza di `app/server/storage` e `app/server/.env` concordata
      con il cliente (database, indice, modelli e segreti: senza, si riparte da zero)
- [ ] il cliente sa che i documenti in formato **`.doc`/`.xls`/`.ppt` (Office
      97-2003) non sono nell'indice** — `sincronizza.sh` li elenca
- [ ] il cliente sa che i **PDF scansionati senza testo** non sono nell'indice
      (serve OCR: vedi [OPERATIVITA.md](OPERATIVITA.md))
- [ ] consegnata la pagina con le tre regole d'uso per i dipendenti
      (vedi [OPERATIVITA.md](OPERATIVITA.md), sezione "Cosa dire ai dipendenti")
