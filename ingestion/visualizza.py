"""
VISUALIZZAZIONE DELLO SPAZIO VETTORIALE
=======================================
Proietta in 2D i chunk salvati in Qdrant e le domande, per vedere dove
"atterra" una domanda rispetto ai documenti.

ATTENZIONE ALL'INGANNO: i vettori vivono in 384 dimensioni. Schiacciarli in 2
butta via moltissima informazione, quindi le distanze che vedi nel disegno sono
solo un'OMBRA di quelle vere. Per questo la pagina mostra anche la matrice dei
coseni reali, calcolati in 384 dimensioni: quelli sono i numeri veri, il
disegno serve solo all'intuizione.

Uso:  python ingestion/visualizza.py
      python ingestion/visualizza.py "prima domanda" "seconda domanda"
"""

import json
import sys
import webbrowser
from pathlib import Path

# Configurazione condivisa: stesso modello, collection e prefissi usati da
# ingest.py e search.py. Prima erano scritti a mano qui, e dopo il cambio di
# nome della collection questo script puntava a una collection inesistente.
sys.path.insert(0, str(Path(__file__).parent))
from search import (  # noqa: E402
    NOME_COLLECTION,
    PREFISSO_DOMANDA,
    QDRANT_URL,
)
from search import NOME_MODELLO_EMBEDDING as NOME_MODELLO  # noqa: E402
from modelli import percorso_modello  # noqa: E402

import numpy as np  # noqa: E402
from qdrant_client import QdrantClient  # noqa: E402
from sentence_transformers import SentenceTransformer  # noqa: E402
from sklearn.decomposition import PCA  # noqa: E402

DOMANDE_DEFAULT = [
    "quanto costa il quadro elettrico industriale?",
    "che DPI servono per lavorare in altezza?",
    "ogni quanto si fa la manutenzione?",
    "come si prepara la carbonara?",
]

USCITA = Path(__file__).parent.parent / "visualizzazione.html"

# Le domande gia' poste con search.py, che le appende a questo file.
STORICO = Path(__file__).parent.parent / "data" / "storico_domande.txt"

# Quante delle ultime domande recuperare dallo storico.
DA_STORICO = 6


def leggi_storico() -> list[str]:
    """
    Ultime domande poste con search.py, senza duplicati e in ordine cronologico.

    search.py e visualizza.py sono processi separati: senza questo file l'uno
    non saprebbe nulla di cosa e' stato chiesto all'altro.
    """
    if not STORICO.exists():
        return []

    righe = [r.strip() for r in STORICO.read_text(encoding="utf-8").splitlines() if r.strip()]

    # dict.fromkeys tiene la PRIMA occorrenza e preserva l'ordine di inserimento:
    # invertendo prima e dopo, ottengo le piu' recenti senza ripetizioni.
    uniche = list(dict.fromkeys(reversed(righe)))[:DA_STORICO]
    return list(reversed(uniche))


def main() -> None:
    # Priorita': 1) domande passate a riga di comando  2) storico di search.py
    #            3) domande di esempio
    if len(sys.argv) > 1:
        domande = sys.argv[1:]
        origine = "argomenti da riga di comando"
    elif (storiche := leggi_storico()):
        domande = storiche
        origine = f"ultime {len(storiche)} domande poste con search.py"
    else:
        domande = DOMANDE_DEFAULT
        origine = "domande di esempio (storico vuoto)"

    print(f"[i] Domande: {origine}")

    modello = SentenceTransformer(percorso_modello(NOME_MODELLO))
    client = QdrantClient(url=QDRANT_URL)

    # --- Recupero i vettori gia' salvati (non li ricalcolo: voglio proprio
    # quelli che stanno nel database).
    punti = client.scroll(
        NOME_COLLECTION, limit=10_000, with_vectors=True, with_payload=True
    )[0]
    if not punti:
        print("Collection vuota: lancia prima ingest.py")
        return

    vettori_chunk = np.array([p.vector for p in punti])
    vettori_domande = modello.encode([PREFISSO_DOMANDA + d for d in domande])

    # --- PCA su chunk E domande INSIEME: devono finire nello stesso sistema di
    # coordinate, altrimenti le posizioni non sarebbero confrontabili.
    tutti = np.vstack([vettori_chunk, vettori_domande])
    pca = PCA(n_components=2)
    proiettati = pca.fit_transform(tutti)
    varianza = float(pca.explained_variance_ratio_.sum())

    # --- Coseni VERI, calcolati in 384 dimensioni (i vettori sono normalizzati,
    # quindi il coseno coincide col prodotto scalare).
    similarita = vettori_domande @ vettori_chunk.T

    n = len(punti)
    dati = {
        "varianza": varianza,
        "dimensioni": int(vettori_chunk.shape[1]),
        "chunk": [
            {
                "x": float(proiettati[i, 0]),
                "y": float(proiettati[i, 1]),
                "fonte": p.payload["fonte"],
                "indice": p.payload["indice_chunk"],
                "testo": p.payload["testo"][:600],
            }
            for i, p in enumerate(punti)
        ],
        "domande": [
            {
                "x": float(proiettati[n + j, 0]),
                "y": float(proiettati[n + j, 1]),
                "testo": d,
                "sim": [float(s) for s in similarita[j]],
            }
            for j, d in enumerate(domande)
        ],
    }

    USCITA.write_text(MODELLO_HTML.replace("__DATI__", json.dumps(dati)), encoding="utf-8")
    print(f"[OK] Scritto {USCITA}")
    print(f"     PCA: le 2 dimensioni mostrate conservano il {varianza:.1%} "
          f"della varianza delle {dati['dimensioni']} originali.")
    for j, d in enumerate(domande, start=1):
        print(f"     D{j}: {d}")
    webbrowser.open(USCITA.as_uri())


MODELLO_HTML = """<!doctype html>
<meta charset="utf-8">
<title>Spazio vettoriale</title>
<style>
  body { font: 14px system-ui, sans-serif; margin: 0; padding: 24px;
         background: #fbfbfa; color: #24211d; }
  h1 { font-size: 18px; margin: 0 0 4px; }
  h2 { font-size: 14px; margin: 24px 0 8px; }
  .nota { color: #6b6560; margin-bottom: 18px; max-width: 78ch; line-height: 1.5; }
  .wrap { display: flex; gap: 20px; flex-wrap: wrap; align-items: flex-start; }
  svg { background: #fff; border: 1px solid #e3ded7; border-radius: 8px; }
  circle, polygon { cursor: pointer; }
  .pannello { flex: 1; min-width: 320px; }
  #info { border: 1px solid #e3ded7; border-radius: 8px; background: #fff;
          padding: 14px; min-height: 150px; margin-top: 12px; }
  #info h3 { margin: 0 0 8px; font-size: 13px; }
  #info pre { white-space: pre-wrap; font: 12px ui-monospace, monospace;
              color: #4a443e; margin: 0; max-height: 230px; overflow: auto; }
  table { border-collapse: collapse; font-size: 12px; }
  th, td { border: 1px solid #e3ded7; padding: 5px 9px; text-align: right; }
  th:first-child, td:first-child { text-align: left; }
  th { background: #f4f1ec; font-weight: 600; }
  .alto { background: #d8ede0; font-weight: 700; }
  .medio { background: #f6f0d8; }
  .legenda { display: flex; gap: 14px; margin-bottom: 10px; flex-wrap: wrap; font-size: 12px; }
  .legenda span { display: flex; align-items: center; gap: 6px; }
  .pallino { width: 11px; height: 11px; border-radius: 50%; display: inline-block; }
  ol.domande { margin: 0; padding-left: 0; list-style: none; font-size: 13px; }
  ol.domande li { display: flex; gap: 8px; align-items: baseline; padding: 5px 0;
                  border-bottom: 1px solid #efeae3; }
  .tag { background: #24211d; color: #fff; border-radius: 4px; padding: 1px 6px;
         font: 600 11px ui-monospace, monospace; flex: none; }
  .match { color: #6b6560; font: 11px ui-monospace, monospace; margin-left: auto;
           flex: none; padding-left: 10px; }
</style>
<h1>Lo spazio vettoriale, proiettato in 2D</h1>
<p class="nota">
  Cerchi = chunk dei documenti. Rombi neri numerati = domande.
  Passa il mouse sopra un punto per vederne il contenuto.
  <b>Attenzione:</b> i vettori veri hanno 384 dimensioni, qui ne vedi 2: le distanze
  del disegno sono un'ombra approssimata di quelle reali. I numeri veri sono
  nella tabella in fondo.
</p>
<div class="wrap">
  <div>
    <div class="legenda" id="legenda"></div>
    <svg id="grafico" width="540" height="420"></svg>
  </div>
  <div class="pannello">
    <h2 style="margin-top:0">Domande</h2>
    <ol class="domande" id="elenco"></ol>
    <div id="info"><h3>Passa il mouse su un punto del grafico</h3></div>
  </div>
</div>
<h2>Coseni reali, calcolati in <span id="dim"></span> dimensioni</h2>
<div id="tabella"></div>
<script>
const D = __DATI__;
const COLORI = ["#c1663a", "#3f7d68", "#5a6ea8", "#a3603f", "#7a5c8e", "#4a7f95"];
const fonti = [...new Set(D.chunk.map(c => c.fonte))];
const colore = f => COLORI[fonti.indexOf(f) % COLORI.length];
const esc = s => s.replace(/</g, "&lt;");
document.getElementById("dim").textContent = D.dimensioni;

document.getElementById("legenda").innerHTML =
  fonti.map(f => `<span><i class="pallino" style="background:${colore(f)}"></i>${esc(f)}</span>`).join("");

// elenco numerato delle domande, con il chunk piu' simile a fianco
document.getElementById("elenco").innerHTML = D.domande.map((q, j) => {
  const k = q.sim.indexOf(Math.max(...q.sim));
  const c = D.chunk[k];
  return `<li><span class="tag">D${j+1}</span><span>${esc(q.testo)}</span>
          <span class="match" style="color:${colore(c.fonte)}">
          &rarr; ${esc(c.fonte.slice(0,18))} #${c.indice} &nbsp;${q.sim[k].toFixed(4)}</span></li>`;
}).join("");

const tutti = [...D.chunk, ...D.domande];
const M = 44, W = 540, H = 420;
const xs = tutti.map(p => p.x), ys = tutti.map(p => p.y);
const sx = v => M + (v - Math.min(...xs)) / ((Math.max(...xs) - Math.min(...xs)) || 1) * (W - 2*M);
const sy = v => H - M - (v - Math.min(...ys)) / ((Math.max(...ys) - Math.min(...ys)) || 1) * (H - 2*M);

let html = "";
// linea tratteggiata verso il chunk col coseno piu' alto (calcolato in 384 dim)
D.domande.forEach(q => {
  const k = q.sim.indexOf(Math.max(...q.sim));
  html += `<line x1="${sx(q.x)}" y1="${sy(q.y)}" x2="${sx(D.chunk[k].x)}" y2="${sy(D.chunk[k].y)}"
           stroke="#cdc6bc" stroke-width="1" stroke-dasharray="3 3"/>`;
});
D.chunk.forEach((c, i) => {
  html += `<circle cx="${sx(c.x)}" cy="${sy(c.y)}" r="9" fill="${colore(c.fonte)}"
           fill-opacity="0.85" stroke="#fff" stroke-width="2" data-t="c" data-i="${i}"/>`;
});
D.domande.forEach((q, j) => {
  const x = sx(q.x), y = sy(q.y);
  html += `<polygon points="${x},${y-11} ${x+11},${y} ${x},${y+11} ${x-11},${y}"
           fill="#24211d" stroke="#fff" stroke-width="2" data-t="q" data-i="${j}"/>
           <text x="${x}" y="${y+4}" fill="#fff" font-size="11" font-weight="700"
           text-anchor="middle" pointer-events="none">${j+1}</text>`;
});
document.getElementById("grafico").innerHTML = html;

const info = document.getElementById("info");
document.getElementById("grafico").addEventListener("mouseover", e => {
  const t = e.target.dataset.t, i = +e.target.dataset.i;
  if (t === "c") {
    const c = D.chunk[i];
    info.innerHTML = `<h3 style="color:${colore(c.fonte)}">${esc(c.fonte)} &mdash; chunk #${c.indice}</h3>
                      <pre>${esc(c.testo)}</pre>`;
  } else if (t === "q") {
    const q = D.domande[i];
    const righe = q.sim.map((s, k) => [s, D.chunk[k]]).sort((a,b) => b[0]-a[0])
      .map(([s, c]) => `  ${s.toFixed(4)}  ${c.fonte} #${c.indice}`).join("\\n");
    info.innerHTML = `<h3>D${i+1}: ${esc(q.testo)}</h3>
                      <pre>coseni reali (${D.dimensioni} dim), dal piu' alto:\\n\\n${righe}</pre>`;
  }
});

let t = `<table><tr><th>domanda</th>` +
  D.chunk.map(c => `<th>${esc(c.fonte.slice(0,11))}<br>#${c.indice}</th>`).join("") + "</tr>";
D.domande.forEach((q, j) => {
  const max = Math.max(...q.sim);
  t += `<tr><td><span class="tag">D${j+1}</span> ${esc(q.testo)}</td>` +
    q.sim.map(s => `<td class="${s === max ? "alto" : s > max - 0.02 ? "medio" : ""}">${s.toFixed(4)}</td>`)
    .join("") + "</tr>";
});
document.getElementById("tabella").innerHTML = t + "</table>";
</script>
"""


if __name__ == "__main__":
    main()
