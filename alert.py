#!/usr/bin/env python3
"""
alert.py - Alert-only. Jalan tiap jam, kirim HANYA kalau ada pemicu. Tanpa pemicu = diam.

Pemicu:
  1. Candle 1H yang baru ditutup bergerak besar (BTC, ETH).
  2. Gerak 4 candle 1H melewati ambang untuk PERTAMA kali (tidak diulang tiap jam).
  3. Event di events.json (impact high/med) mulai dalam < 60 menit.
Tanpa file status: tiap candle dan tiap event hanya cocok dengan satu run per jam.

Kirim: topik "intel" di routes.json (atau env TELEGRAM_CHAT_ID / TELEGRAM_THREAD_ID).
Tes   : python alert.py --demo --dry   (data palsu dengan pemicu, PNG ke alert_out/)
"""
import os
import sys
from datetime import datetime, timedelta, timezone

import rexxlib as R

DRY = "--dry" in sys.argv or os.getenv("DRY_RUN") == "1"
DEMO = "--demo" in sys.argv
OUT_DIR = os.getenv("OUT_DIR", "alert_out")
TOPIC_KEY = "intel"

# ------------------------------------------------------------------ SETELAN
COINS = {"BTC-USDT": 1.0, "ETH-USDT": 1.4}   # pengali ambang per koin
T_1H = 2.5            # % gerak candle 1H (open ke close)
T_4H = 5.0            # % gerak 4 candle 1H
MAX_AGE_MIN = 75      # candle lebih tua dari ini (sejak ditutup) diabaikan
EVENT_LEAD_MIN = 60


def evaluate(inst, scale, candles, now):
    closed = [c for c in candles if c["confirmed"]]
    rows = []
    if len(closed) < 5:
        return rows
    c0 = closed[0]
    age = now - (c0["ts"] + timedelta(hours=1))
    if not (timedelta(0) <= age <= timedelta(minutes=MAX_AGE_MIN)):
        print(f"[info] {inst}: candle terakhir {R.fmt_dt(c0['ts'])} di luar jendela")
        return rows
    coin = inst.split("-")[0]
    t1, t4 = T_1H * scale, T_4H * scale

    chg = (c0["c"] / c0["o"] - 1) * 100
    if abs(chg) >= t1:
        rng = (c0["h"] - c0["l"]) / c0["l"] * 100
        rows.append({
            "label": f"{coin} · candle 1H",
            "color": R.RED if chg < 0 else R.GRN,
            "main": f"{coin} {chg:+.1f}% dalam 1 jam",
            "main_color": R.RED if chg < 0 else R.GRN,
            "sub": (f"Candle {R.fmt_dt(c0['ts'], False)} WIB: "
                    f"{R.price(c0['o'])} ke {R.price(c0['c'])}. "
                    f"Range H-L {rng:.1f}%. Ambang {t1:.1f}%."),
        })

    m0 = (closed[0]["c"] / closed[3]["o"] - 1) * 100
    m1 = (closed[1]["c"] / closed[4]["o"] - 1) * 100
    if abs(m0) >= t4 and abs(m1) < t4:
        rows.append({
            "label": f"{coin} · 4 jam",
            "color": R.RED if m0 < 0 else R.GRN,
            "main": f"{coin} {m0:+.1f}% dalam 4 jam",
            "main_color": R.RED if m0 < 0 else R.GRN,
            "sub": (f"{R.price(closed[3]['o'])} ke {R.price(closed[0]['c'])}. "
                    f"Pertama kali melewati ambang {t4:.1f}%."),
        })
    return rows


def event_rows(events, now):
    rows = []
    for e in events:
        d = e["dt"] - now
        if timedelta(0) <= d < timedelta(minutes=EVENT_LEAD_MIN) and \
                e["impact"] in ("high", "med"):
            sub = f"Mulai {R.fmt_dt(e['dt'])} WIB, dalam {R.fmt_delta(d)}."
            if e["note"]:
                sub += f" {e['note']}"
            rows.append({"label": "Event < 60 menit",
                         "color": R.RED if e["impact"] == "high" else R.YEL,
                         "main": e["title"], "sub": sub})
    return rows


def main():
    now = datetime.now(timezone.utc)
    rows = []
    if DEMO:
        for inst, scale in COINS.items():
            lm = -3.4 if inst.startswith("BTC") else 1.0
            rows += evaluate(inst, scale,
                             R.demo_candles(12, 1, 59000 if inst.startswith("BTC") else 1800,
                                            seed=3, last_move=lm), now)
        events = [{"title": "FOMC (keputusan suku bunga)",
                   "dt": now + timedelta(minutes=40), "impact": "high",
                   "note": "Jam perkiraan, cek ulang."}]
    else:
        events = R.load_events("events.json")
        for inst, scale in COINS.items():
            c = R.okx_candles(inst, "1H", 12)
            if not c:
                print(f"[warn] {inst} candle gagal, dilewati")
                continue
            rows += evaluate(inst, scale, c, now)
    rows += event_rows(events, now)

    if not rows:
        print("[info] tidak ada pemicu, tidak kirim apa-apa")
        return
    w = now.astimezone(R.WIB)
    png = R.render_rows("ALERT", f"{w.day} {R.BULAN[w.month - 1]} {w:%H:%M} WIB",
                        rows[:4],
                        footer="Cek SL semua posisi terbuka. Ambang adalah "
                               "heuristik. Bukan saran finansial.")
    R.save_or_send([png], f"Alert {w:%H:%M} WIB", TOPIC_KEY, DRY, OUT_DIR,
                   "alert")


if __name__ == "__main__":
    main()
