#!/usr/bin/env python3
"""
brief.py - Brief pagi: SATU kartu gambar, 5 baris, menggantikan kartu harian lain.

Baris: STATUS, EVENT, BTC (level kunci), BATAS risiko, VOLATILITAS.
Data : OKX (candle harian BTC; candle 1D OKX berganti hari 00:00 GMT+8) + events.json (manual).
Kirim: topik "pasar" di routes.json (atau env TELEGRAM_CHAT_ID / TELEGRAM_THREAD_ID).

Tes tanpa kirim : python brief.py --dry         (simpan PNG ke brief_out/)
Tes data palsu  : python brief.py --demo --dry
"""
import os
import sys
from datetime import datetime, timedelta, timezone

import rexxlib as R

DRY = "--dry" in sys.argv or os.getenv("DRY_RUN") == "1"
DEMO = "--demo" in sys.argv
OUT_DIR = os.getenv("OUT_DIR", "brief_out")
TOPIC_KEY = "pasar"

# ------------------------------------------------------------------ SETELAN
INST = "BTC-USDT"
EVENT_SHOW_H = 48        # tampilkan event dalam N jam ke depan
EVENT_WARN_H = 24        # event impact tinggi dalam N jam -> HATI-HATI
VOL_SPIKE = 1.5          # range kemarin >= x kali rata-rata 20 hari -> HATI-HATI

COMP_START = datetime(2026, 12, 8, 0, 0, tzinfo=R.GMT8)
COMP_END = datetime(2026, 12, 22, 23, 59, tzinfo=R.GMT8)
COMP = {"loss": 500, "profit": 300, "dd": 600, "balance": 10000,
        "risk_pct": 0.5}
PERSONAL_RULE = "Risiko $1 per trade, maks $3 per hari, stop kalau kalah 3x."


def get_candles():
    if DEMO:
        return R.demo_candles(40, 24)
    c = R.okx_candles(INST, "1D", 40)
    if not c:
        sys.exit("[error] OKX candle kosong / gagal")
    return c


def analyze(candles):
    closed = [c for c in candles if c["confirmed"]]
    if len(closed) < 8:
        sys.exit("[error] candle terlalu sedikit")
    cur = candles[0]
    y = closed[0]
    last7 = closed[:7]
    rngs = [(c["h"] - c["l"]) for c in closed[1:21]]
    avg_rng = sum(rngs) / len(rngs)
    return {
        "price": cur["c"],
        "open": cur["o"] if not cur["confirmed"] else None,
        "pdh": y["h"], "pdl": y["l"], "pdc": y["c"],
        "h7": max(c["h"] for c in last7), "l7": min(c["l"] for c in last7),
        "y_rng": y["h"] - y["l"], "avg_rng": avg_rng,
        "y_rng_pct": (y["h"] - y["l"]) / y["c"] * 100,
        "avg_rng_pct": avg_rng / y["c"] * 100,
        "ratio": (y["h"] - y["l"]) / avg_rng if avg_rng else 0,
    }


def build_rows(a, events, now):
    horizon = now + timedelta(hours=EVENT_SHOW_H)
    upcoming = [e for e in events if now <= e["dt"] <= horizon]
    future_any = [e for e in events if e["dt"] >= now]
    reasons = []
    for e in upcoming:
        if e["impact"] == "high" and e["dt"] - now <= timedelta(
                hours=EVENT_WARN_H):
            reasons.append(f"{e['title']} dalam {R.fmt_delta(e['dt'] - now)}")
    if a["ratio"] >= VOL_SPIKE:
        reasons.append(f"range kemarin {a['ratio']:.1f}x rata-rata")
    caution = bool(reasons)

    rows = [{
        "label": "Status",
        "color": R.YEL if caution else R.GRN,
        "main": "HATI-HATI" if caution else "NORMAL",
        "main_color": R.YEL if caution else R.GRN,
        "sub": ("; ".join(reasons) if caution else
                "Tidak ada event besar dalam 24 jam dan volatilitas biasa."),
    }]

    # EVENT
    if upcoming:
        e = upcoming[0]
        sub = f"{R.fmt_dt(e['dt'])} WIB, dalam {R.fmt_delta(e['dt'] - now)}"
        if len(upcoming) > 1:
            e2 = upcoming[1]
            sub += f". Lalu: {e2['title']}, {R.fmt_dt(e2['dt'])} WIB"
        if e["note"]:
            sub += f". {e['note']}"
        hot = e["impact"] == "high" and e["dt"] - now <= timedelta(
            hours=EVENT_WARN_H)
        rows.append({"label": "Event makro", "color": R.RED if hot else R.YEL,
                     "main": e["title"], "sub": sub})
    else:
        sub = (f"Tidak ada event di events.json untuk {EVENT_SHOW_H} jam "
               "ke depan.")
        if not future_any:
            sub += " File belum berisi event ke depan, isi manual."
        rows.append({"label": "Event makro", "color": R.GRY,
                     "main": "Tidak ada event terjadwal", "sub": sub})

    # BTC
    chg = ""
    if a["open"]:
        chg = f" ({(a['price'] / a['open'] - 1) * 100:+.1f}% dari open hari)"
    rows.append({
        "label": "BTC level kunci", "color": R.GRY,
        "main": f"${R.price(a['price'])}{chg}",
        "sub": (f"Kemarin: H {R.price(a['pdh'])} · L {R.price(a['pdl'])}. "
                f"7 hari: H {R.price(a['h7'])} · L {R.price(a['l7'])}."),
    })

    # BATAS
    g8 = now.astimezone(R.GMT8)
    limits = (f"Rugi harian -${COMP['loss']}, profit harian "
              f"+${COMP['profit']}, drawdown -${COMP['dd']}.")
    risk_usd = COMP["balance"] * COMP["risk_pct"] / 100
    if now < COMP_START:
        rows.append({"label": "Batas risiko", "color": R.YEL,
                     "main": f"Kompetisi mulai dalam "
                             f"{R.fmt_delta(COMP_START - now)}",
                     "sub": f"{limits} Hitung sisa kuota di Penjaga Kompetisi."})
    elif now <= COMP_END:
        n = (g8.date() - COMP_START.date()).days + 1
        total = (COMP_END.date() - COMP_START.date()).days + 1
        rows.append({"label": "Batas risiko", "color": R.YEL,
                     "main": f"Kompetisi hari ke-{n} dari {total}",
                     "sub": f"{limits} Risiko per trade {COMP['risk_pct']:g}% "
                            f"= ${risk_usd:.0f}."})
    else:
        rows.append({"label": "Batas risiko", "color": R.GRY,
                     "main": "Aturan jurnal lu", "sub": PERSONAL_RULE})

    # VOLATILITAS
    vcol = R.YEL if a["ratio"] >= VOL_SPIKE else R.GRY
    rows.append({
        "label": "Volatilitas", "color": vcol,
        "main": f"Range kemarin {a['y_rng_pct']:.1f}% dari harga",
        "sub": (f"{a['ratio']:.1f}x rata-rata 20 hari "
                f"({a['avg_rng_pct']:.1f}%). Ambang hati-hati {VOL_SPIKE:g}x."),
    })
    return rows


def main():
    now = datetime.now(timezone.utc)
    if DEMO:
        events = [{"title": "FOMC (keputusan suku bunga)",
                   "dt": now + timedelta(hours=19), "impact": "high",
                   "note": "Jam perkiraan, cek ulang."},
                  {"title": "CPI AS", "dt": now + timedelta(hours=40),
                   "impact": "med", "note": ""}]
    else:
        events = R.load_events("events.json")
    a = analyze(get_candles())
    rows = build_rows(a, events, now)
    w = now.astimezone(R.WIB)
    sub = f"{R.HARI[w.weekday()]}, {w.day} {R.BULAN[w.month - 1]} {w.year} · {w:%H:%M} WIB"
    png = R.render_rows("BRIEF PAGI", sub, rows,
                        footer="Sumber: OKX, events.json. Ambang status adalah "
                               "heuristik. Bukan saran finansial.")
    R.save_or_send([png], f"Brief pagi {w.day} {R.BULAN[w.month - 1]}",
                   TOPIC_KEY, DRY, OUT_DIR, "brief")


if __name__ == "__main__":
    main()
