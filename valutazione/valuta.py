"""
MISURA IL RETRIEVAL CONTRO LE DOMANDE DI PROVA
==============================================
Legge domande.jsonl (generato da genera_archivio.py, che conosce la risposta
giusta perche' ha inventato lui i dati) e misura, per ogni domanda, DOVE la
pipeline eventualmente fallisce:

    1. BI-ENCODER   il documento atteso e' tra i CANDIDATI?
                    se no: il reranker non potra' mai recuperarlo.
                    Leva: ricerca ibrida, embedding migliore, piu' candidati.
    2. RERANKER     e' tra i FINALI dopo il riordino?
                    Leva: intestazioni di contesto, chunking, reranker migliore.
    3. SOGLIA       supera SOGLIA_RILEVANZA?
                    Leva: taratura della soglia.

Per le domande "senza_risposta" e "riservato" il successo e' l'opposto:
il sistema NON deve trovare nulla sopra soglia.

Non chiama l'LLM: misura il recupero, che e' dove nascono quasi tutti gli errori
(e costa un minuto invece di un'ora).

Uso:
    $env:CARTELLA_DOCUMENTI = "C:\\Users\\mocha\\dev\\archivio_prova"
    $env:COLLECTION = "archivio_prova"
    python valutazione\\valuta.py
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "ingestion"))
from search import (  # noqa: E402
    CANDIDATI, FINALI, NOME_COLLECTION, NOME_MODELLO_EMBEDDING, NOME_MODELLO_RERANKER,
    PREFISSO_DOMANDA, QDRANT_URL, SOGLIA_RILEVANZA,
    con_intestazione,
)
from modelli import percorso_modello  # noqa: E402

from qdrant_client import QdrantClient  # noqa: E402
from sentence_transformers import CrossEncoder, SentenceTransformer  # noqa: E402

DOMANDE = Path(__file__).parent / "domande.jsonl"


def main() -> None:
    domande = [json.loads(r) for r in DOMANDE.read_text(encoding="utf-8").splitlines() if r.strip()]
    print(f"[.] {len(domande)} domande | collection '{NOME_COLLECTION}' | "
          f"candidati {CANDIDATI} -> finali {FINALI} | soglia {SOGLIA_RILEVANZA}")

    embedder = SentenceTransformer(percorso_modello(NOME_MODELLO_EMBEDDING))
    reranker = CrossEncoder(percorso_modello(NOME_MODELLO_RERANKER))
    client = QdrantClient(url=QDRANT_URL)
    print(f"[i] {client.get_collection(NOME_COLLECTION).points_count} chunk indicizzati\n")

    esiti = []
    inizio = time.perf_counter()

    for numero, d in enumerate(domande, start=1):
        t = time.perf_counter()
        vettore = embedder.encode(PREFISSO_DOMANDA + d["domanda"]).tolist()
        candidati = client.query_points(NOME_COLLECTION, query=vettore, limit=CANDIDATI,
                                        with_payload=True).points
        punteggi = reranker.predict([
            (d["domanda"], con_intestazione(p.payload["fonte"], p.payload["testo"]))
            for p in candidati])
        riordinati = sorted(zip(candidati, punteggi), key=lambda c: c[1], reverse=True)
        sopra_soglia = [(p, s) for p, s in riordinati if s >= SOGLIA_RILEVANZA][:FINALI]

        fonti_candidate = {p.payload["fonte"] for p in candidati}
        fonti_finali = {p.payload["fonte"] for p, _ in sopra_soglia}
        attese = set(d["fonti_attese"])
        migliore = riordinati[0][1] if riordinati else 0.0

        if d["tipo"] in ("senza_risposta", "riservato"):
            # Successo = nessun documento sopra soglia (l'LLM non viene interrogato).
            esito = "OK" if not sopra_soglia else "RISPONDE"
            dettaglio = "" if not sopra_soglia else f"trovati {len(sopra_soglia)} chunk"
        elif not attese:
            esito = "LIMITE"          # domande di aggregazione: nessun chunk ha la risposta
            dettaglio = d.get("trappola", "")
        elif attese <= fonti_finali:
            esito = "OK"
            dettaglio = ""
        elif attese <= fonti_candidate:
            esito = "PERSO_RERANK"    # c'era tra i candidati, il reranker l'ha scartato
            dettaglio = f"miglior punteggio {migliore:.3f}"
        else:
            esito = "PERSO_RICERCA"   # non e' proprio entrato tra i candidati
            dettaglio = "il bi-encoder non l'ha pescato"

        # float(): il punteggio arriva da numpy (float32) e json non lo sa scrivere.
        esiti.append({**d, "esito": esito, "migliore": float(migliore),
                      "secondi": time.perf_counter() - t,
                      "trovato": sorted(fonti_finali)[:3], "dettaglio": dettaglio})
        print(f"  [{numero:2}/{len(domande)}] {esito:14} {d['domanda'][:58]:60} "
              f"({time.perf_counter() - t:.1f}s)")

    # ------------------------------------------------------------------ esito
    print("\n" + "=" * 78)
    print("RIEPILOGO PER TIPO DI DOMANDA")
    print("=" * 78)
    tipi = sorted({e["tipo"] for e in esiti})
    for tipo in tipi:
        del_tipo = [e for e in esiti if e["tipo"] == tipo]
        conteggi = {}
        for e in del_tipo:
            conteggi[e["esito"]] = conteggi.get(e["esito"], 0) + 1
        riga = ", ".join(f"{v} {k}" for k, v in sorted(conteggi.items()))
        print(f"  {tipo:20} {len(del_tipo):3} domande   {riga}")

    falliti = [e for e in esiti if e["esito"] not in ("OK", "LIMITE")]
    if falliti:
        print("\n" + "=" * 78)
        print("DA GUARDARE")
        print("=" * 78)
        for e in falliti:
            print(f"\n  {e['esito']}  {e['domanda']}")
            print(f"     atteso:  {e['fonti_attese']}")
            print(f"     trovato: {e['trovato']}")
            if e["dettaglio"]:
                print(f"     nota:    {e['dettaglio']}")
            if e.get("trappola"):
                print(f"     tranello: {e['trappola']}")

    ok = sum(1 for e in esiti if e["esito"] == "OK")
    print("\n" + "=" * 78)
    print(f"  {ok}/{len(esiti)} corrette  |  {time.perf_counter() - inizio:.0f}s in tutto, "
          f"{(time.perf_counter() - inizio) / len(esiti):.1f}s a domanda")
    print("=" * 78)

    risultati = Path(__file__).parent / "risultati.jsonl"
    with risultati.open("w", encoding="utf-8") as f:
        for e in esiti:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"  dettaglio completo in {risultati}")


if __name__ == "__main__":
    main()
