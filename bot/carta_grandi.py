"""PROVA SU CARTA DAL VIVO delle strategie promosse sulle criptovalute grandi (SOLDI FINTI).

Due portafogli da 50 € finti ciascuno, partiti il giorno INIZIO e ricalcolati ogni giorno con i dati nuovi:
- Tendenza: le monete dove "Sopra la media di 50 giorni" è stata promossa, 50 € divisi in parti uguali.
  Ogni giorno: dentro se la chiusura di ieri è sopra la media di 50 giorni, altrimenti in contanti.
- Funding: le monete dove "Sempre dentro" è stata promossa. Moneta comprata + vendita allo scoperto sul perpetuo,
  si incassa il funding. Dal vivo il funding viene da Hyperliquid (Binance blocca i server di GitHub negli USA).

Le monete sono scelte il primo giorno e scritte in risultati/carta_grandi_scelte.json: poi non cambiano più.

Uso: python -m bot.carta_grandi   (gira ogni giorno su GitHub)
Scrive: risultati/carta_grandi.json (per la Sala comando) e risultati/carta_grandi.md
"""
import json
from datetime import datetime, timezone

import pandas as pd
import requests

from bot import funding, tendenza
from bot.dati import carica_candele
from bot.regole import RADICE

INIZIO = "2026-11-28"
CAPITALE_EUR = 50.0
RISULTATI = RADICE / "risultati"
SCELTE = RISULTATI / "carta_grandi_scelte.json"
STRATEGIA_TENDENZA = "Sopra la media di 50 giorni"


def scelte() -> dict:
    if SCELTE.exists():
        return json.loads(SCELTE.read_text())
    t = json.loads((RISULTATI / "tendenza.json").read_text())
    f = json.loads((RISULTATI / "funding.json").read_text())
    cambio = float(requests.get("https://data-api.binance.vision/api/v3/ticker/price",
                                params={"symbol": "EURUSDT"}, timeout=20).json()["price"])
    s = {"inizio": INIZIO, "cambio_eur_usd": cambio,
         "tendenza": [r["moneta"] for r in t if r["strategia"] == STRATEGIA_TENDENZA and r["promossa"]],
         "funding": [r["moneta"] for r in f if r["strategia"] == "Sempre dentro" and r["promossa"]]}
    SCELTE.write_text(json.dumps(s, ensure_ascii=False, indent=1))
    return s


def portafoglio_tendenza(monete: list[str]) -> dict:
    inizio = pd.Timestamp(INIZIO, tz="UTC")
    quota = CAPITALE_EUR / len(monete)
    totale, dentro, fuori = 0.0, [], []
    for m in monete:
        c, _ = carica_candele(f"{m}USDT", "1d", 400)
        c = c.reset_index(drop=True)
        segnale = c["close"] > c["close"].rolling(50).mean()
        da = max(int((c["apertura"] < inizio).sum()) - 1, 0)   # il giorno prima dell'inizio: lì si decide il primo giorno
        pezzo, s = c.iloc[da:].reset_index(drop=True), segnale.iloc[da:].reset_index(drop=True)
        valore = quota * float(tendenza.simula(pezzo, s).iloc[-1]) if len(pezzo) > 1 else quota
        totale += valore
        (dentro if bool(segnale.iloc[-1]) else fuori).append(m)
    return {"id": "tendenza", "nome": "Tendenza", "capitale_eur": round(totale, 2),
            "variazione_pct": round((totale / CAPITALE_EUR - 1) * 100, 2),
            "frase": f"Sopra la media di 50 giorni su {', '.join(monete)}: dentro quando il prezzo è sopra la media, "
                     "fuori in contanti quando ci scende sotto.",
            "dettaglio": f"Oggi dentro: {', '.join(dentro) or 'nessuna'} · fuori: {', '.join(fuori) or 'nessuna'}"}


def funding_hyperliquid(moneta: str, dal_ms: int) -> pd.DataFrame:
    righe, inizio = [], dal_ms
    while True:
        r = requests.post("https://api.hyperliquid.xyz/info", json={"type": "fundingHistory", "coin": moneta, "startTime": inizio},
                          timeout=30)
        r.raise_for_status()
        blocco = r.json()
        if not blocco:
            break
        righe += blocco
        if len(blocco) < 500:
            break
        inizio = blocco[-1]["time"] + 1
    return pd.DataFrame({"quando": pd.to_datetime([x["time"] for x in righe], unit="ms", utc=True),
                         "tasso": [float(x["fundingRate"]) for x in righe]})


def portafoglio_funding(monete: list[str]) -> dict:
    dal_ms = int(pd.Timestamp(INIZIO, tz="UTC").timestamp() * 1000)
    quota = CAPITALE_EUR / len(monete)
    totale, mancanti, pagamenti, incassato = 0.0, [], 0, []
    for m in monete:
        try:
            f = funding_hyperliquid(m, dal_ms)
        except (requests.RequestException, ValueError, KeyError):
            f = None
        if f is None or f.empty:
            mancanti.append(m)
            totale += quota * (1 - funding.COSTO_GIRO * funding.ESPOSIZIONE)
            continue
        totale += quota * float(funding.simula(f, sempre=True).iloc[-1]) / (1 - funding.COSTO_GIRO * funding.ESPOSIZIONE)
        pagamenti = max(pagamenti, len(f))   # l'ultima uscita simulata non c'è ancora: si è ancora dentro
        incassato.append(f"{m} {f['tasso'].sum() * funding.ESPOSIZIONE * 100:+.3f}%")
    return {"id": "funding", "nome": "Funding", "capitale_eur": round(totale, 2),
            "variazione_pct": round((totale / CAPITALE_EUR - 1) * 100, 2),
            "frase": f"Moneta comprata + vendita allo scoperto uguale su {', '.join(monete)}: il prezzo si annulla, "
                     "si incassa il funding ogni ora (Hyperliquid).",
            "dettaglio": f"{pagamenti} pagamenti di funding; incassato finora (prima dei costi): {', '.join(incassato) or '—'}"
                         + (f" · dati mancanti per {', '.join(mancanti)}" if mancanti else "")}


def main() -> None:
    s = scelte()
    righe = [portafoglio_tendenza(s["tendenza"]), portafoglio_funding(s["funding"])]
    adesso = datetime.now(timezone.utc)
    for r in righe:
        r.update(dal=INIZIO, aggiornato=f"{adesso:%d/%m/%Y %H:%M} UTC")
    (RISULTATI / "carta_grandi.json").write_text(json.dumps(righe, ensure_ascii=False, indent=1), encoding="utf-8")
    (RISULTATI / "carta_grandi.md").write_text("\n".join(
        [f"# Criptovalute grandi su carta dal vivo — {adesso:%d/%m/%Y %H:%M} UTC", "",
         f"**Soldi finti.** Partenza {INIZIO} con {CAPITALE_EUR:.0f} € finti per portafoglio.", ""]
        + [f"- **{r['nome']}**: {r['capitale_eur']:.2f} € ({r['variazione_pct']:+.2f}%) · {r['dettaglio']}" for r in righe] + [""]),
        encoding="utf-8")
    print("\n".join(f"{r['nome']}: {r['capitale_eur']} € ({r['variazione_pct']:+}%) · {r['dettaglio']}" for r in righe))


if __name__ == "__main__":
    main()
