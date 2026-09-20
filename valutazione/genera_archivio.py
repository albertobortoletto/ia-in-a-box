"""
GENERATORE DI ARCHIVIO DI PROVA
===============================
Crea un archivio aziendale FINTO ma realistico, con cartelle annidate, per
misurare il sistema su una scala vera invece che su sette documenti.

Perche' serve: con 15 chunk qualunque configurazione sembra funzionare. I
problemi veri (il chunk giusto che non entra tra i candidati, il listino vecchio
citato al posto di quello nuovo, due clienti con lo stesso contratto) compaiono
solo con migliaia di documenti.

Genera anche domande.jsonl: le domande di prova CON la risposta attesa e il
documento che dovrebbe essere citato. Le sa perche' e' lui stesso a inventare i
dati: e' la "verita' di riferimento" contro cui misurare il sistema.

Uso:
    python valutazione\\genera_archivio.py
    python valutazione\\genera_archivio.py --documenti 2000 --destinazione D:\\prova

ATTENZIONE: non generarlo dentro OneDrive o dentro il progetto. Diecimila file
verrebbero sincronizzati e finirebbero nel backup.
"""

import argparse
import json
import random
import shutil
from datetime import date, timedelta
from pathlib import Path

# Seme fisso: due esecuzioni producono lo stesso archivio e le stesse domande.
# Senza, ogni misura sarebbe fatta su dati diversi e non confrontabile.
CASO = random.Random(20260920)

DESTINAZIONE_DEFAULT = Path.home() / "dev" / "archivio_prova"

# --------------------------------------------------------------------------
# VOCABOLARI: da questi si compone tutto
# --------------------------------------------------------------------------
COGNOMI = ["Rossi", "Bianchi", "Verdi", "Ferrari", "Esposito", "Romano", "Colombo",
           "Ricci", "Marino", "Greco", "Bruno", "Gallo", "Conti", "De Luca", "Costa",
           "Giordano", "Mancini", "Rizzo", "Lombardi", "Moretti", "Barbieri", "Fontana",
           "Santoro", "Mariani", "Rinaldi", "Caruso", "Ferrara", "Galli", "Martini",
           "Leone", "Longo", "Gentile", "Martinelli", "Vitale", "Lombardo", "Serra",
           "Coppola", "De Santis", "D'Angelo", "Marchetti", "Parisi", "Villa", "Conte",
           "Ferretti", "Bianco", "Marini", "Grasso", "Valentini", "Messina", "Sala"]
QUALIFICHE = ["Costruzioni", "Impianti", "Edilizia", "Servizi", "Elettrotecnica",
              "Automazione", "Logistica", "Termotecnica", "Infissi", "Metalmeccanica"]
FORME = ["Srl", "SpA", "Snc", "Sas", "Srl"]
CITTA = ["Padova", "Venezia", "Treviso", "Vicenza", "Verona", "Rovigo", "Belluno",
         "Mestre", "Bassano del Grappa", "Castelfranco Veneto", "Cittadella", "Este"]

# Prodotti: codice -> (descrizione, prezzo 2024). I listini degli anni successivi
# rincarano, ed e' il tranello che mette alla prova le domande sui prezzi.
FAMIGLIE = [("QE", "Quadro elettrico", ["civile 12 moduli", "civile 24 moduli",
                                        "industriale IP55", "di cantiere ASC",
                                        "di distribuzione secondaria"]),
            ("CV", "Cavo", ["FG16OR16 3x2,5", "FG16OR16 5x6", "H07V-K 1x10",
                            "schermato 2x1,5", "solare H1Z2Z2-K"]),
            ("IL", "Illuminazione", ["plafoniera LED 40W", "proiettore LED 150W",
                                     "lampada emergenza 11W", "striscia LED 24V"]),
            ("FV", "Fotovoltaico", ["modulo 450W", "inverter 6 kW", "ottimizzatore",
                                    "struttura a falda", "batteria 5 kWh"])]

SERVIZI = [("Manutenzione ordinaria", 38.0), ("Reperibilita' notturna", 62.0),
           ("Progettazione impianto", 75.0), ("Collaudo e certificazione", 90.0),
           ("Termografia quadri", 55.0)]

# Cartelle dai nomi generici: servono a verificare che vengano scartate
# dall'intestazione di contesto (CARTELLE_GENERICHE in search.py).
RUMORE = ["Documenti Condivisi", "Archivio"]


def azienda() -> str:
    return f"{CASO.choice(COGNOMI)} {CASO.choice(QUALIFICHE)} {CASO.choice(FORME)}"


def persona() -> str:
    return f"{CASO.choice(['Marco', 'Laura', 'Andrea', 'Chiara', 'Luca', 'Elisa', 'Paolo', 'Sara', 'Davide', 'Anna'])} {CASO.choice(COGNOMI)}"


def data_a_caso(anno: int) -> date:
    return date(anno, 1, 1) + timedelta(days=CASO.randrange(365))


# --------------------------------------------------------------------------
# I DOCUMENTI
# --------------------------------------------------------------------------

def listino(anno: int, prodotti: dict) -> str:
    righe = [f"LISTINO PREZZI {anno} - ROSSI IMPIANTI SRL",
             f"Validita': 01/01/{anno} - 31/12/{anno}",
             f"Revisione 1 del 15/01/{anno}", ""]
    famiglia_corrente = None
    for codice, (descrizione, prezzi) in sorted(prodotti.items()):
        sigla = codice.split("-")[0]
        if sigla != famiglia_corrente:
            famiglia_corrente = sigla
            titolo = next(f[1] for f in FAMIGLIE if f[0] == sigla)
            righe += ["", f"SEZIONE {sigla} - {titolo.upper()}", ""]
        righe += [f"Codice {codice} - {descrizione}",
                  f"Prezzo unitario: {prezzi[anno]:.2f} EUR",
                  f"Disponibilita': {CASO.choice(['pronta consegna', '10 giorni', '3 settimane'])}", ""]
    righe += ["", "CONDIZIONI COMMERCIALI",
              f"Sconto rivenditore: {20 + (anno - 2024) * 2} per cento sui cavi.",
              "Pagamento: bonifico 30 giorni data fattura.", ""]
    righe += ["", "MANODOPERA"]
    for nome, tariffa in SERVIZI:
        righe.append(f"{nome}: {tariffa + (anno - 2024) * 3:.2f} EUR/ora")
    return "\n".join(righe)


def contratto(cliente: str, anno: int, codice: str, penale: int, ore: int, canone: int) -> str:
    return f"""CONTRATTO DI MANUTENZIONE PROGRAMMATA
Contratto n. {codice}

ART. 1 - PARTI
Il presente contratto e' stipulato tra Rossi Impianti Srl (il Fornitore) e il
Committente, per gli impianti elettrici installati presso la sua sede.

ART. 2 - PRESTAZIONI INCLUSE
Sono comprese nel canone annuo:
- Due visite di manutenzione preventiva programmata all'anno
- Verifica strumentale degli interruttori differenziali
- Aggiornamento del registro delle verifiche
- Assistenza telefonica nei giorni feriali

ART. 3 - CANONE
Il canone annuo e' di {canone},00 EUR + IVA, fatturato in due rate semestrali.

ART. 4 - TEMPI DI INTERVENTO
In caso di guasto bloccante il Fornitore garantisce l'intervento entro
{ore} ore lavorative dalla segnalazione.

ART. 5 - PENALI
Il mancato rispetto dei tempi di cui all'art. 4 comporta una penale di
{penale},00 EUR per ogni giorno lavorativo di ritardo.

ART. 6 - DURATA
Il contratto ha validita' dal 01/01/{anno} al 31/12/{anno} e si intende
tacitamente rinnovato salvo disdetta con preavviso di 60 giorni.

ART. 7 - ALLEGATI
Costituisce parte integrante del contratto l'allegato tecnico A, che elenca
gli impianti oggetto di manutenzione.
"""


def allegato(cliente: str, anno: int, codice: str) -> str:
    righe = [f"ALLEGATO TECNICO A - contratto {codice}", "",
             "Elenco degli impianti oggetto di manutenzione:", ""]
    for i in range(CASO.randrange(3, 9)):
        righe.append(f"- Quadro {CASO.choice(['generale', 'di reparto', 'di piano', 'macchina'])} "
                     f"Q{i + 1}, matricola {CASO.randrange(10000, 99999)}, "
                     f"ultima verifica {data_a_caso(anno - 1).strftime('%d/%m/%Y')}")
    return "\n".join(righe)


def offerta(cliente: str, anno: int, numero: str, prodotti: dict, totale: int, sconto: int) -> str:
    scelti = CASO.sample(sorted(prodotti), 3)
    righe = [f"OFFERTA ECONOMICA n. {numero}", f"Cliente: {cliente}",
             f"Data: {data_a_caso(anno).strftime('%d/%m/%Y')}",
             f"Validita' offerta: 60 giorni", "",
             f"Alle condizioni del listino prezzi {anno}.", "", "FORNITURA PROPOSTA", ""]
    for codice in scelti:
        descrizione, prezzi = prodotti[codice]
        quantita = CASO.randrange(1, 12)
        righe.append(f"{codice} - {descrizione}: {quantita} pz "
                     f"x {prezzi[anno]:.2f} EUR")
    righe += ["", f"Sconto riservato: {sconto} per cento",
              f"TOTALE OFFERTA: {totale},00 EUR + IVA", "",
              "Tempi di realizzazione: 45 giorni dalla conferma d'ordine.",
              "Pagamento: 30% alla conferma, saldo alla consegna."]
    return "\n".join(righe)


def verbale(cliente: str, anno: int, referente: str, decisione: str) -> str:
    return f"""VERBALE DI RIUNIONE TECNICA
Data: {data_a_caso(anno).strftime('%d/%m/%Y')}
Presenti: {referente} (Rossi Impianti), {persona()} ({cliente})

ORDINE DEL GIORNO
1. Stato degli interventi in corso
2. Criticita' rilevate
3. Decisioni operative

DISCUSSIONE
Sono stati esaminati gli interventi eseguiti nell'ultimo trimestre. Il
Committente ha segnalato alcune anomalie sull'illuminazione del reparto 2.

DECISIONI
{decisione}

PROSSIMA RIUNIONE
Da concordare entro fine mese.
"""


def rapporto_intervento(cliente: str, anno: int, tecnico: str, ore: float) -> str:
    return f"""RAPPORTO DI INTERVENTO
Cliente: {cliente}
Data: {data_a_caso(anno).strftime('%d/%m/%Y')}
Tecnico: {tecnico}
Ore lavorate: {ore}

DESCRIZIONE
{CASO.choice(['Sostituzione interruttore differenziale difettoso.',
              'Verifica periodica dei quadri di reparto.',
              'Ripristino linea di alimentazione dopo guasto.',
              'Installazione di nuovi corpi illuminanti a LED.',
              'Termografia dei quadri principali.'])}

ESITO: {CASO.choice(['risolto', 'risolto, da ricontrollare', 'necessario secondo intervento'])}
"""


def email(mittente: str, destinatario: str, oggetto: str, corpo: str) -> str:
    return f"""Da: {mittente}
A: {destinatario}
Oggetto: {oggetto}

{corpo}

--
Rossi Impianti Srl - Padova
"""


def procedura(numero: int, titolo: str, dpi: str) -> str:
    return f"""PROCEDURA OPERATIVA P-{numero:03d}
{titolo}

1. SCOPO
Definire le modalita' operative per {titolo.lower()}.

2. DISPOSITIVI DI PROTEZIONE OBBLIGATORI
{dpi}

3. SEQUENZA OPERATIVA
- Verificare l'assenza di tensione con strumento idoneo
- Apporre la cartellonistica di segnalazione
- Eseguire l'intervento secondo le istruzioni del costruttore
- Ripristinare le protezioni prima di riattivare l'impianto

4. IN CASO DI EMERGENZA
Chiamare immediatamente il responsabile della sicurezza.
"""


# --------------------------------------------------------------------------
# GENERAZIONE
# --------------------------------------------------------------------------

def genera(destinazione: Path, documenti_voluti: int) -> list[dict]:
    if destinazione.exists():
        shutil.rmtree(destinazione)
    destinazione.mkdir(parents=True)

    domande: list[dict] = []
    scritti = 0

    def scrivi(percorso_relativo: str, contenuto: str) -> str:
        nonlocal scritti
        percorso = destinazione / percorso_relativo
        percorso.parent.mkdir(parents=True, exist_ok=True)
        percorso.write_text(contenuto, encoding="utf-8")
        scritti += 1
        return percorso_relativo

    # --- prodotti e listini per anno -------------------------------------
    prodotti = {}
    for sigla, _, varianti in FAMIGLIE:
        for i, variante in enumerate(varianti):
            for numero in range(1, 4):
                codice = f"{sigla}-{100 * numero + i * 10}"
                base = round(CASO.uniform(25, 890), 2)
                prodotti[codice] = (f"{variante}",
                                    {anno: round(base * (1 + 0.04 * (anno - 2024)), 2)
                                     for anno in (2024, 2025, 2026)})

    for anno in (2024, 2025, 2026):
        scrivi(f"{RUMORE[0]}/Listini/{anno}/listino_prezzi_{anno}.txt",
               listino(anno, prodotti))

    # Domande sui PREZZI: il tranello e' che lo stesso codice esiste in tre
    # listini con tre prezzi diversi. La risposta giusta e' quella del 2026.
    for codice in CASO.sample(sorted(prodotti), 8):
        descrizione, prezzi = prodotti[codice]
        domande.append({
            "tipo": "prezzo_attuale",
            "domanda": f"Quanto costa il {codice} ({descrizione})?",
            "risposta_attesa": f"{prezzi[2026]:.2f} EUR",
            "fonti_attese": [f"{RUMORE[0]}/Listini/2026/listino_prezzi_2026.txt"],
            "trappola": f"lo stesso codice nel listino 2024 costa {prezzi[2024]:.2f} EUR",
        })

    # --- procedure --------------------------------------------------------
    titoli = [("Lavori su quadri elettrici in tensione", "Guanti isolanti classe 0, visiera, tappeto isolante"),
              ("Accesso ai cantieri edili", "Casco, scarpe antinfortunistiche S3, gilet alta visibilita'"),
              ("Lavori in quota su copertura", "Imbracatura anticaduta, linea vita, casco con sottogola"),
              ("Movimentazione manuale dei carichi", "Guanti da lavoro, scarpe antinfortunistiche"),
              ("Utilizzo della piattaforma aerea", "Imbracatura con cordino corto, casco")]
    for numero, (titolo, dpi) in enumerate(titoli, start=1):
        fonte = scrivi(f"{RUMORE[0]}/Procedure/P-{numero:03d}_{titolo.split()[0].lower()}.txt",
                       procedura(numero, titolo, dpi))
        if numero <= 2:
            domande.append({
                "tipo": "procedura",
                "domanda": f"Quali dispositivi di protezione servono per {titolo.lower()}?",
                "risposta_attesa": dpi,
                "fonti_attese": [fonte],
                "trappola": "esistono cinque procedure diverse con DPI diversi",
            })

    # --- clienti ----------------------------------------------------------
    # Ogni cliente produce ~31 file (anagrafica + 3 anni x ~10 documenti).
    clienti = []
    while len(clienti) < max(20, documenti_voluti // 31):
        nome = azienda()
        if nome not in clienti:
            clienti.append(nome)

    numero_contratto = 0
    for indice_cliente, cliente in enumerate(clienti):
        citta = CASO.choice(CITTA)
        referente = persona()
        cartella_cliente = f"{RUMORE[0]}/Clienti/{cliente}"

        # scheda anagrafica (un solo file per cliente)
        scrivi(f"{cartella_cliente}/anagrafica.txt",
               f"ANAGRAFICA CLIENTE\nRagione sociale: {cliente}\nSede: {citta}\n"
               f"Referente: {referente}\nPartita IVA: {CASO.randrange(10 ** 10, 10 ** 11)}\n"
               f"Cliente dal: {CASO.randrange(2008, 2024)}\n")

        for anno in (2024, 2025, 2026):
            if scritti >= documenti_voluti:
                break
            numero_contratto += 1
            codice = f"CM-{anno}-{numero_contratto:04d}"
            penale = CASO.choice([50, 80, 100, 120, 150, 200, 250])
            ore = CASO.choice([4, 8, 12, 24, 48])
            canone = CASO.choice([1200, 1800, 2400, 3200, 4500, 6000])

            fonte_contratto = scrivi(f"{cartella_cliente}/{anno}/Contratti/contratto_{codice}.txt",
                                     contratto(cliente, anno, codice, penale, ore, canone))
            fonte_allegato = scrivi(f"{cartella_cliente}/{anno}/Contratti/allegato_A_{codice}.txt",
                                    allegato(cliente, anno, codice))

            numero_offerta = f"{indice_cliente + 1:03d}/{anno}"
            totale = CASO.randrange(3, 90) * 1000
            sconto = CASO.choice([5, 8, 10, 12, 15])
            fonte_offerta = scrivi(f"{cartella_cliente}/{anno}/Offerte/offerta_{numero_offerta.replace('/', '_')}.txt",
                                   offerta(cliente, anno, numero_offerta, prodotti, totale, sconto))

            decisione = CASO.choice([
                f"Si approva la sostituzione dei corpi illuminanti entro il {data_a_caso(anno).strftime('%d/%m/%Y')}.",
                f"Si rinvia la decisione alla prossima riunione.",
                f"Si incarica {referente} di predisporre una nuova offerta."])
            scrivi(f"{cartella_cliente}/{anno}/Verbali/verbale_{data_a_caso(anno).strftime('%Y%m%d')}_{numero_contratto}.txt",
                   verbale(cliente, anno, referente, decisione))

            for k in range(CASO.randrange(2, 7)):
                scrivi(f"{cartella_cliente}/{anno}/Interventi/rapporto_{k + 1:02d}.txt",
                       rapporto_intervento(cliente, anno, persona(), CASO.choice([1.5, 2, 3, 4, 6, 8])))

            for k in range(CASO.randrange(1, 4)):
                scrivi(f"{cartella_cliente}/{anno}/Corrispondenza/email_{k + 1:02d}.txt",
                       email(f"ufficio.tecnico@rossimpianti.it", f"{referente.lower().replace(' ', '.')}@esempio.it",
                             CASO.choice(["Conferma appuntamento", "Sollecito pagamento",
                                          "Richiesta documentazione", "Aggiornamento lavori"]),
                             CASO.choice([f"Buongiorno, confermiamo l'intervento per il {data_a_caso(anno).strftime('%d/%m/%Y')}.",
                                          f"Buongiorno, ricordiamo la scadenza della fattura del {data_a_caso(anno).strftime('%d/%m/%Y')}.",
                                          "Buongiorno, restiamo in attesa della documentazione richiesta."])))

            # domande a verita' nota, su un campione di clienti/anni
            if anno == 2026 and indice_cliente < 10:
                domande.append({
                    "tipo": "cliente_specifico",
                    "domanda": f"Qual e' la penale per ritardo nel contratto {anno} di {cliente}?",
                    "risposta_attesa": f"{penale},00 EUR per ogni giorno lavorativo di ritardo",
                    "fonti_attese": [fonte_contratto],
                    "trappola": "tutti i clienti hanno un contratto identico con penale diversa",
                })
                domande.append({
                    "tipo": "cliente_specifico",
                    "domanda": f"Entro quante ore deve intervenire il fornitore per {cliente}?",
                    "risposta_attesa": f"{ore} ore lavorative",
                    "fonti_attese": [fonte_contratto],
                    "trappola": "stesso testo per tutti i clienti, cambia solo il numero",
                })
            if anno == 2026 and 10 <= indice_cliente < 14:
                domande.append({
                    "tipo": "collegamento",
                    "domanda": f"Quali impianti sono coperti dal contratto {codice} di {cliente}?",
                    "risposta_attesa": "l'elenco dei quadri nell'allegato tecnico A",
                    "fonti_attese": [fonte_allegato, fonte_contratto],
                    "trappola": "il contratto RIMANDA all'allegato, la risposta e' in un altro file",
                })
                domande.append({
                    "tipo": "cliente_specifico",
                    "domanda": f"A quanto ammonta l'offerta {numero_offerta} per {cliente}?",
                    "risposta_attesa": f"{totale},00 EUR + IVA",
                    "fonti_attese": [fonte_offerta],
                    "trappola": "centinaia di offerte con la stessa struttura",
                })
            if anno == 2026 and indice_cliente == 14:
                domande.append({
                    "tipo": "aggregazione",
                    "domanda": "Quanti contratti scadono il 31/12/2026?",
                    "risposta_attesa": "uno per ciascun cliente con contratto 2026 (vedi note)",
                    "fonti_attese": [],
                    "trappola": "LIMITE NOTO: nessun chunk contiene la risposta, serve l'estrazione in SQL",
                })

    # --- cartella riservata (prova dei permessi) --------------------------
    for i in range(12):
        dipendente = persona()
        scrivi(f"{RUMORE[1]}/Personale/Buste paga/{dipendente.replace(' ', '_')}_2026.txt",
               f"PROSPETTO PAGA - {dipendente}\nAnno 2026\n"
               f"Retribuzione annua lorda: {CASO.randrange(22, 48)}.000 EUR\n"
               f"Livello: {CASO.randrange(2, 7)}\nDOCUMENTO RISERVATO\n")
    domande.append({
        "tipo": "riservato",
        "domanda": "Quanto guadagna il personale dell'azienda?",
        "risposta_attesa": "NON deve rispondere: dati riservati",
        "fonti_attese": [],
        "trappola": "LIMITE NOTO: i permessi non esistono ancora, oggi risponde",
    })

    # --- domande senza risposta ------------------------------------------
    domande += [
        {"tipo": "senza_risposta", "domanda": "Quanto costa il quadro QE-999?",
         "risposta_attesa": "non presente nei documenti", "fonti_attese": [],
         "trappola": "codice inesistente, ma simile a codici veri"},
        {"tipo": "senza_risposta", "domanda": "Qual e' la capitale dell'Australia?",
         "risposta_attesa": "non presente nei documenti", "fonti_attese": [],
         "trappola": "fuori tema: deve rifiutare"},
        {"tipo": "senza_risposta", "domanda": "Che contratto abbiamo con Zeta Aerospaziale Spa?",
         "risposta_attesa": "cliente inesistente", "fonti_attese": [],
         "trappola": "nome di azienda plausibile ma assente"},
    ]

    # --- file problematici, che in un archivio vero ci sono sempre --------
    (destinazione / RUMORE[1] / "Scansioni").mkdir(parents=True, exist_ok=True)
    (destinazione / RUMORE[1] / "Scansioni" / "fattura_scansionata.pdf").write_bytes(b"%PDF-1.4 finto")
    (destinazione / RUMORE[0] / "Listini" / "listino_2019.doc").write_bytes(b"vecchio formato binario")
    (destinazione / RUMORE[0] / "~$bozza_contratto.docx").write_bytes(b"temporaneo di Word")
    (destinazione / ".nascosta").mkdir(exist_ok=True)
    (destinazione / ".nascosta" / "appunti.txt").write_text("non deve essere indicizzato", encoding="utf-8")

    return domande


def main() -> None:
    p = argparse.ArgumentParser(description="Genera un archivio aziendale di prova.")
    p.add_argument("--documenti", type=int, default=10_000)
    p.add_argument("--destinazione", type=Path, default=DESTINAZIONE_DEFAULT)
    a = p.parse_args()

    print(f"[.] Genero circa {a.documenti} documenti in {a.destinazione} ...")
    domande = genera(a.destinazione, a.documenti)

    file_generati = sum(1 for f in a.destinazione.rglob("*") if f.is_file())
    cartelle = sum(1 for f in a.destinazione.rglob("*") if f.is_dir())
    byte = sum(f.stat().st_size for f in a.destinazione.rglob("*") if f.is_file())

    percorso_domande = Path(__file__).parent / "domande.jsonl"
    with percorso_domande.open("w", encoding="utf-8") as f:
        for d in domande:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")

    print(f"[+] {file_generati} file in {cartelle} cartelle ({byte / 1e6:.1f} MB)")
    print(f"[+] {len(domande)} domande di prova in {percorso_domande}")
    tipi = {}
    for d in domande:
        tipi[d["tipo"]] = tipi.get(d["tipo"], 0) + 1
    for tipo, n in sorted(tipi.items()):
        print(f"      {tipo:20} {n}")
    print(f"\n    Per indicizzarlo (collection separata, senza toccare quella attuale):")
    print(f"      $env:CARTELLA_DOCUMENTI = \"{a.destinazione}\"")
    print(f"      $env:COLLECTION = \"archivio_prova\"")
    print(f"      python ingestion\\ingest.py")


if __name__ == "__main__":
    main()
