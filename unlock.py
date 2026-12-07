#!/usr/bin/env python3
"""
unlock.py - Kartu gambar unlock token koin rank 1-100 (7 hari ke depan) -> Telegram.

Sumber data : CoinGecko (top 100, harga, suplai, volume) + DefiLlama (jadwal unlock)
              + unlock_manual.json (opsional, isi sendiri kalau ada yang kurang)
Output      : gambar PNG (Pillow) dikirim lewat sendPhoto.
Kirim ke    : tujuan dibaca dari routes.json (topik "intel") atau env
              TELEGRAM_CHAT_ID / TELEGRAM_THREAD_ID. Token: env TELEGRAM_TOKEN.

Tes tanpa kirim (simpan PNG ke folder unlock_out/) : python unlock.py --dry
Tes dengan data palsu                              : python unlock.py --demo --dry
Kartu "Cara baca" dikirim tiap Senin, atau paksa dengan --guide / env GUIDE=1.
"""
import io
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests
from PIL import Image, ImageDraw, ImageFont

# ------------------------------------------------------------------ SETELAN
TOP_N = 100            # jumlah koin teratas berdasarkan market cap
DAYS_AHEAD = 7         # jendela unlock ke depan (hari)
MIN_USD = 1_000_000    # tampilkan jika nilai unlock >= ini ...
MIN_PCT_CIRC = 1.0     # ... atau >= % ini dari suplai beredar
TOPIC_KEY = "intel"    # nama topik di routes.json
MANUAL_FILE = "unlock_manual.json"
ROWS_PER_IMG = 6       # jumlah koin per gambar
WATERMARK = "achevtaaa"
OUT_DIR = os.getenv("OUT_DIR", "unlock_out")

DRY = "--dry" in sys.argv or os.getenv("DRY_RUN") == "1"
DEMO = "--demo" in sys.argv
GUIDE_FORCE = "--guide" in sys.argv or os.getenv("GUIDE") == "1"
WIB = timezone(timedelta(hours=7))
HEADERS = {"User-Agent": "Mozilla/5.0 (unlock-bot)"}
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
         "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

# warna
BG = (13, 17, 23)
CARD = (22, 27, 34)
TXT = (230, 237, 243)
MUTED = (139, 148, 158)
RED = (248, 81, 73)
YEL = (210, 153, 34)
GRN = (63, 185, 80)
GRY = (110, 118, 129)
W = 1080
PAD = 28


# ------------------------------------------------------------------ UTIL
def fetch(url, params=None, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=40)
            if r.status_code == 429:
                time.sleep(15 * (i + 1))
                continue
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa
            print(f"[warn] {url} gagal ({e}) percobaan {i + 1}/{tries}")
            time.sleep(4)
    return None


def num(x):
    if isinstance(x, (list, tuple)):
        return float(sum(v for v in x if isinstance(v, (int, float))))
    return float(x) if isinstance(x, (int, float)) else 0.0


def fmt_usd(x):
    if x >= 1e9:
        return f"${x / 1e9:.2f}B"
    if x >= 1e6:
        return f"${x / 1e6:.1f}M"
    if x >= 1e3:
        return f"${x / 1e3:.0f}K"
    return f"${x:.0f}"


def fmt_tok(x):
    if x >= 1e9:
        return f"{x / 1e9:.2f}B"
    if x >= 1e6:
        return f"{x / 1e6:.2f}M"
    if x >= 1e3:
        return f"{x / 1e3:.0f}K"
    return f"{x:.0f}"


def fmt_date(dt):
    d = dt.astimezone(WIB)
    return f"{d.day} {BULAN[d.month - 1]} {d:%H:%M}"


# ------------------------------------------------------------------ DATA
def top_coins():
    if DEMO:
        return [
            {"id": "hyperliquid", "symbol": "hype", "market_cap_rank": 10,
             "current_price": 67.3, "circulating_supply": 237_630_841,
             "total_volume": 732_388_213},
            {"id": "ethena", "symbol": "ena", "market_cap_rank": 54,
             "current_price": 0.1066, "circulating_supply": 13_500_000_000,
             "total_volume": 166_428_258},
            {"id": "lighter", "symbol": "lit", "market_cap_rank": 83,
             "current_price": 2.79, "circulating_supply": 250_000_000,
             "total_volume": 29_214_448},
        ]
    data = fetch("https://api.coingecko.com/api/v3/coins/markets", {
        "vs_currency": "usd", "order": "market_cap_desc",
        "per_page": TOP_N, "page": 1, "sparkline": "false"})
    if not isinstance(data, list) or not data:
        sys.exit("[error] CoinGecko gagal / kosong")
    return data


def llama_unlocks(start, end):
    """Kembalikan list event: {id, sym, dt, tokens, note}."""
    if DEMO:
        return [
            {"id": "hyperliquid", "sym": "HYPE",
             "dt": start + timedelta(days=4), "tokens": 9_920_000,
             "note": "Jadwal Tokenomist; distribusi aktual bulan lalu jauh "
                     "lebih kecil"},
            {"id": "ethena", "sym": "ENA",
             "dt": start + timedelta(days=5), "tokens": 40_630_000,
             "note": ""},
            {"id": "lighter", "sym": "LIT",
             "dt": start + timedelta(days=6), "tokens": 7_500_000,
             "note": ""},
        ]
    data = fetch("https://api.llama.fi/emissions")
    out = []
    if not isinstance(data, list):
        print("[warn] DefiLlama kosong / format berubah, lanjut tanpa itu")
        return out
    for p in data:
        if not isinstance(p, dict):
            continue
        gid = str(p.get("gecko_id") or "").lower()
        sym = str(p.get("tSymbol") or "").upper()
        evs = []
        ne = p.get("nextEvent")
        if isinstance(ne, dict):
            evs.append(ne)
        elif isinstance(ne, list):
            evs += [e for e in ne if isinstance(e, dict)]
        evs += [e for e in (p.get("events") or []) if isinstance(e, dict)]
        seen = set()
        for e in evs:
            ts = e.get("date") or e.get("timestamp")
            tok = e.get("toUnlock")
            tok = num(tok if tok is not None else e.get("noOfTokens"))
            if not isinstance(ts, (int, float)) or tok <= 0:
                continue
            if ts > 1e12:
                ts /= 1000
            dt = datetime.fromtimestamp(ts, timezone.utc)
            if not (start <= dt <= end) or (gid, ts) in seen:
                continue
            seen.add((gid, ts))
            out.append({"id": gid, "sym": sym, "dt": dt, "tokens": tok,
                        "note": ""})
    return out


def manual_unlocks(start, end):
    if DEMO or not os.path.exists(MANUAL_FILE):
        return []
    try:
        rows = json.load(open(MANUAL_FILE, encoding="utf-8"))
    except Exception as e:  # noqa
        print(f"[warn] {MANUAL_FILE} tidak terbaca ({e})")
        return []
    out = []
    for r in rows:
        try:
            dt = datetime.fromisoformat(str(r["date"]))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if start <= dt <= end:
                out.append({"id": str(r.get("id", "")).lower(),
                            "sym": str(r["symbol"]).upper(), "dt": dt,
                            "tokens": float(r["tokens"]),
                            "note": str(r.get("note", ""))})
        except Exception as e:  # noqa
            print(f"[warn] baris manual dilewati: {r} ({e})")
    return out


def build_rows(coins, events):
    by_id = {c["id"]: c for c in coins}
    by_sym = {}
    for c in coins:
        by_sym.setdefault(str(c["symbol"]).upper(), c)
    rows, seen = [], set()
    for ev in events:           # manual datang duluan -> menimpa duplikat
        c = by_id.get(ev["id"]) if ev["id"] else None
        if c is None and not ev["id"]:
            c = by_sym.get(ev["sym"])
        if c is None:
            continue
        key = (c["id"], ev["dt"].date())
        if key in seen:
            continue
        seen.add(key)
        price = c.get("current_price") or 0
        circ = c.get("circulating_supply") or 0
        vol = c.get("total_volume") or 0
        usd = ev["tokens"] * price
        pc = ev["tokens"] / circ * 100 if circ else 0
        pv = usd / vol * 100 if vol else 0
        if usd < MIN_USD and pc < MIN_PCT_CIRC:
            continue
        rows.append({"sym": str(c["symbol"]).upper(),
                     "rank": c.get("market_cap_rank"), "dt": ev["dt"],
                     "tok": ev["tokens"], "usd": usd, "pc": pc, "pv": pv,
                     "note": ev["note"]})
    rows.sort(key=lambda r: (r["dt"], -r["usd"]))
    return rows


def level_pc(pc):
    return RED if pc >= 2 else YEL if pc >= 0.5 else GRY


def level_pv(pv):
    return RED if pv >= 100 else YEL if pv >= 30 else GRY


def row_color(r):
    for a, b in ((level_pc(r["pc"]), level_pv(r["pv"])),):
        if RED in (a, b):
            return RED
        if YEL in (a, b):
            return YEL
    return GRY


# ------------------------------------------------------------------ GAMBAR
_FONT_FILES = {
    "regular": ["DejaVuSans.ttf", "LiberationSans-Regular.ttf"],
    "bold": ["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"],
    "italic": ["DejaVuSans-Oblique.ttf", "LiberationSans-Italic.ttf"],
}
_FONT_DIRS = ["", "/usr/share/fonts/truetype/dejavu/",
              "/usr/share/fonts/truetype/liberation/",
              "/usr/share/fonts/dejavu/", "/usr/share/fonts/TTF/"]
_font_cache = {}


def font(style, size):
    key = (style, size)
    if key in _font_cache:
        return _font_cache[key]
    f = None
    for name in _FONT_FILES[style]:
        for d in _FONT_DIRS:
            try:
                f = ImageFont.truetype(d + name, size)
                break
            except Exception:  # noqa
                continue
        if f:
            break
    if f is None:
        print("[warn] font TTF tidak ketemu, pakai font bawaan Pillow")
        f = ImageFont.load_default(size)
    _font_cache[key] = f
    return f


_M = ImageDraw.Draw(Image.new("RGB", (1, 1)))


def tw(text, f):
    return _M.textlength(text, font=f)


def fit(text, f, maxw):
    if tw(text, f) <= maxw:
        return text
    while text and tw(text + "…", f) > maxw:
        text = text[:-1]
    return text.rstrip() + "…"


def wrap(text, f, maxw):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if tw(t, f) <= maxw:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def mix(c, k=0.22):
    return tuple(int(c[i] * k + BG[i] * (1 - k)) for i in range(3))


def chip(d, x, y, text, color, size=24):
    f = font("regular", size)
    w = int(tw(text, f)) + 30
    h = 40
    d.rounded_rectangle((x, y, x + w, y + h), radius=20, fill=mix(color),
                        outline=color, width=2)
    d.text((x + 15, y + h / 2), text, font=f, fill=TXT, anchor="lm")
    return x + w + 12


def header(d, title, sub, page=None, pages=None):
    d.text((PAD, 16), WATERMARK, font=font("italic", 20), fill=MUTED)
    d.text((PAD, 46), title, font=font("bold", 44), fill=TXT)
    d.text((PAD, 106), sub, font=font("regular", 26), fill=MUTED)
    if page and pages and pages > 1:
        d.text((W - PAD, 118), f"{page}/{pages}", font=font("regular", 26),
               fill=MUTED, anchor="rm")
    return 160


def new_img(h):
    img = Image.new("RGB", (W, h), BG)
    return img, ImageDraw.Draw(img)


def to_png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def row_height(r):
    return 168 + (38 if r["note"] else 0)


def legend(d, y):
    x = PAD
    for color, label in ((RED, "≥2% suplai / ≥100% vol"),
                         (YEL, "≥0.5% / ≥30%"), (GRY, "lainnya")):
        d.ellipse((x, y + 6, x + 16, y + 22), fill=color)
        d.text((x + 26, y + 14), label, font=font("regular", 21), fill=MUTED,
               anchor="lm")
        x += 26 + int(tw(label, font("regular", 21))) + 34
    d.text((PAD, y + 46),
           "Ambang = heuristik. Sumber: DefiLlama, CoinGecko. Bukan saran "
           "finansial.", font=font("regular", 20), fill=MUTED)


def render_data_image(chunk, start, end, page, pages):
    gap = 16
    h = 160 + sum(row_height(r) + gap for r in chunk) + 110
    img, d = new_img(h)
    y = header(d, f"UNLOCK TOKEN TOP {TOP_N}",
               f"{fmt_date(start)} - {fmt_date(end)} WIB", page, pages)
    for r in chunk:
        rh = row_height(r)
        x0, x1, y0, y1 = PAD, W - PAD, y, y + rh
        d.rounded_rectangle((x0, y0, x1, y1), radius=18, fill=CARD)
        col = row_color(r)
        d.rounded_rectangle((x0, y0 + 14, x0 + 10, y1 - 14), radius=5,
                            fill=col)
        sf = font("bold", 42)
        d.text((x0 + 34, y0 + 18), r["sym"], font=sf, fill=TXT)
        rk = f"#{r['rank']}" if r["rank"] else ""
        d.text((x0 + 34 + tw(r["sym"], sf) + 14, y0 + 34), rk,
               font=font("regular", 26), fill=MUTED)
        d.text((x1 - 26, y0 + 40), fmt_date(r["dt"]),
               font=font("regular", 28), fill=TXT, anchor="rm")
        d.text((x0 + 34, y0 + 78),
               f"{fmt_tok(r['tok'])} token  ≈  {fmt_usd(r['usd'])}",
               font=font("bold", 30), fill=TXT)
        cx = x0 + 34
        cx = chip(d, cx, y0 + 118, f"{r['pc']:.2f}% suplai beredar",
                  level_pc(r["pc"]))
        chip(d, cx, y0 + 118, f"{r['pv']:.0f}% vol 24j",
             level_pv(r["pv"]))
        if r["note"]:
            d.text((x0 + 34, y0 + 170),
                   fit("ℹ " + r["note"], font("italic", 22), x1 - x0 - 68),
                   font=font("italic", 22), fill=MUTED)
        y += rh + gap
    legend(d, y + 6)
    return to_png(img)


def render_empty_image(start, end):
    img, d = new_img(420)
    y = header(d, f"UNLOCK TOKEN TOP {TOP_N}",
               f"{fmt_date(start)} - {fmt_date(end)} WIB")
    d.rounded_rectangle((PAD, y, W - PAD, y + 150), radius=18, fill=CARD)
    f = font("regular", 28)
    lines = wrap(f"Tidak ada unlock terdeteksi (≥ {fmt_usd(MIN_USD)} atau "
                 f"≥ {MIN_PCT_CIRC:g}% suplai) untuk koin top {TOP_N}. "
                 "Data bisa tidak lengkap, cek Tokenomist untuk memastikan.",
                 f, W - 2 * PAD - 60)
    ty = y + 24
    for ln in lines[:4]:
        d.text((PAD + 30, ty), ln, font=f, fill=TXT)
        ty += 38
    legend(d, y + 168)
    return to_png(img)


GUIDE = [
    ("Unlock ≠ otomatis dump", TXT, False, [
        "Unlock = token BISA dijual, bukan SUDAH dijual. Jadwalnya publik, "
        "jadi sering sudah priced in. Pasar lebih sering bergerak sebelum "
        "dan sesudah tanggalnya, bukan tepat di hari itu."]),
    ("Cenderung DUMP", RED, True, [
        "Penerima tim / investor (bukan komunitas)",
        "Jumlah besar dibanding volume 24 jam",
        "Harga sudah naik jauh sebelum unlock",
        "Token dikirim ke exchange"]),
    ("Cenderung PUMP / SQUEEZE", GRN, True, [
        "Jumlah kecil dibanding volume",
        "Float kecil (suplai beredar sedikit)",
        "Short sudah ramai (funding negatif) = bahan squeeze"]),
    ("Sebelum entry", YEL, True, [
        "1. Cek % suplai & % volume di kartu",
        "2. Cek penerima, cliff atau linear",
        "3. Cek funding & OI, jangan short di tengah short ramai",
        "4. Jadwal belum tentu sama dengan distribusi aktual",
        "5. Mau short? Tunggu breakdown setelah unlock, jangan "
        "antisipasi. SL wajib"]),
]


def render_guide_image():
    body_f = font("regular", 26)
    maxw = W - 2 * PAD - 80
    blocks, total = [], 0
    for title, color, bullets, items in GUIDE:
        lines = []
        for it in items:
            wl = wrap(it, body_f, maxw - (28 if bullets and not it[0].isdigit()
                                          else 0))
            lines.append(wl)
        h = 28 + 44 + sum(len(wl) * 36 + 8 for wl in lines) + 18
        blocks.append((title, color, bullets, lines, h))
        total += h + 16
    img, d = new_img(160 + total + 30)
    y = header(d, "CARA BACA UNLOCK", "Ringkasan sebelum ambil keputusan")
    for title, color, bullets, lines, h in blocks:
        d.rounded_rectangle((PAD, y, W - PAD, y + h), radius=18, fill=CARD)
        d.rounded_rectangle((PAD, y + 14, PAD + 10, y + h - 14), radius=5,
                            fill=color)
        d.text((PAD + 34, y + 20), title, font=font("bold", 30), fill=color)
        ty = y + 28 + 44
        for wl in lines:
            for i, ln in enumerate(wl):
                dot = bullets and not wl[0][:1].isdigit()
                if dot and i == 0:
                    d.text((PAD + 34, ty), "•", font=body_f, fill=MUTED)
                x = PAD + 34 + (28 if dot else 0)
                d.text((x, ty), ln, font=body_f, fill=TXT)
                ty += 36
            ty += 8
        y += h + 16
    return to_png(img)


def make_images(rows, start, end):
    imgs = []
    if rows:
        chunks = [rows[i:i + ROWS_PER_IMG]
                  for i in range(0, len(rows), ROWS_PER_IMG)]
        for i, ch in enumerate(chunks, 1):
            imgs.append(render_data_image(ch, start, end, i, len(chunks)))
    else:
        imgs.append(render_empty_image(start, end))
    monday = datetime.now(WIB).weekday() == 0
    if GUIDE_FORCE or monday or DEMO:
        imgs.append(render_guide_image())
    return imgs


# ------------------------------------------------------------------ KIRIM
def resolve_target():
    chat = os.getenv("TELEGRAM_CHAT_ID")
    thread = os.getenv("TELEGRAM_THREAD_ID")
    if chat:
        return chat, thread
    try:
        routes = json.load(open("routes.json", encoding="utf-8"))
    except Exception as e:  # noqa
        sys.exit(f"[error] routes.json tidak terbaca ({e}); "
                 "atau set TELEGRAM_CHAT_ID")
    chat = (routes.get("group") or routes.get("chat_id")
            or routes.get("group_id"))
    topics = routes.get("topics") if isinstance(routes.get("topics"),
                                                 dict) else routes
    t = topics.get(TOPIC_KEY)
    if isinstance(t, dict):
        t = t.get("thread_id") or t.get("topic") or t.get("id")
    if not chat:
        sys.exit("[error] chat/group tidak ketemu di routes.json")
    return chat, t


def send(images, caption):
    chat, thread = resolve_target()
    token = os.environ.get("TELEGRAM_TOKEN")
    if not token:
        sys.exit("[error] env TELEGRAM_TOKEN kosong")
    for i, png in enumerate(images):
        data = {"chat_id": chat}
        if thread:
            data["message_thread_id"] = int(thread)
        if i == 0 and caption:
            data["caption"] = caption
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendPhoto", data=data,
            files={"photo": (f"unlock_{i + 1}.png", png, "image/png")},
            timeout=60)
        if not r.ok:
            sys.exit(f"[error] Telegram menolak: {r.status_code} {r.text}")
        time.sleep(1)
    print("[ok] terkirim")


def main():
    now = datetime.now(timezone.utc)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = now + timedelta(days=DAYS_AHEAD)
    coins = top_coins()
    events = manual_unlocks(start, end) + llama_unlocks(start, end)
    rows = build_rows(coins, events)
    print(f"[info] {len(coins)} koin, {len(events)} event, "
          f"{len(rows)} lolos filter")
    images = make_images(rows, now, end)
    caption = (f"Unlock token top {TOP_N}: {fmt_date(now)} - "
               f"{fmt_date(end)} WIB")
    if DRY:
        os.makedirs(OUT_DIR, exist_ok=True)
        for i, png in enumerate(images, 1):
            p = os.path.join(OUT_DIR, f"unlock_{i}.png")
            with open(p, "wb") as fh:
                fh.write(png)
            print("[dry] tersimpan:", os.path.abspath(p))
        return
    send(images, caption)


if __name__ == "__main__":
    main()
