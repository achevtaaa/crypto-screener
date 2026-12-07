"""rexxlib.py - helper bersama untuk brief.py dan alert.py (gambar, OKX, Telegram, events)."""
import io
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone

import requests
from PIL import Image, ImageDraw, ImageFont

WIB = timezone(timedelta(hours=7))
GMT8 = timezone(timedelta(hours=8))
WATERMARK = "achevtaaa"
HEADERS = {"User-Agent": "Mozilla/5.0 (rexx-bot)"}
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
HARI3 = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
         "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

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


# ------------------------------------------------------------------ UMUM
def fetch(url, params=None, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=40)
            if r.status_code == 429:
                time.sleep(10 * (i + 1))
                continue
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa
            print(f"[warn] {url} gagal ({e}) percobaan {i + 1}/{tries}")
            time.sleep(3)
    return None


def fmt_dt(dt, with_day=True):
    d = dt.astimezone(WIB)
    s = f"{d.day} {BULAN[d.month - 1]} {d:%H:%M}"
    return f"{HARI3[d.weekday()]} {s}" if with_day else s


def fmt_delta(td):
    mins = int(td.total_seconds() // 60)
    if mins < 0:
        return "sudah lewat"
    if mins < 60:
        return f"{mins} menit"
    h, m = divmod(mins, 60)
    if h < 48:
        return f"{h}j {m}m" if m else f"{h} jam"
    return f"{h // 24} hari {h % 24}j"


def price(x):
    if x >= 1000:
        return f"{x:,.0f}"
    if x >= 1:
        return f"{x:,.2f}"
    return f"{x:.4f}"


# ------------------------------------------------------------------ DATA
def okx_candles(inst, bar, limit=60):
    """List candle terbaru dulu: {ts(UTC), o, h, l, c, confirmed}."""
    d = fetch("https://www.okx.com/api/v5/market/candles",
              {"instId": inst, "bar": bar, "limit": limit})
    if not isinstance(d, dict) or d.get("code") != "0" or not d.get("data"):
        return None
    out = []
    for r in d["data"]:
        try:
            out.append({"ts": datetime.fromtimestamp(int(r[0]) / 1000,
                                                     timezone.utc),
                        "o": float(r[1]), "h": float(r[2]), "l": float(r[3]),
                        "c": float(r[4]), "confirmed": str(r[8]) == "1"})
        except Exception:  # noqa
            continue
    return out or None


def demo_candles(n, hours, base=59000.0, seed=7, last_move=None):
    """Candle sintetis (terbaru dulu) untuk tes tanpa internet."""
    rnd = random.Random(seed)
    now = datetime.now(timezone.utc)
    step = timedelta(hours=hours)
    open_ts = now.replace(minute=0, second=0, microsecond=0)
    if hours >= 24:
        open_ts = open_ts.replace(hour=16) - (
            timedelta(days=1) if now.hour < 16 else timedelta(0))
    cs, px = [], base
    for i in range(n):
        o = px
        chg = rnd.uniform(-0.012, 0.012)
        c = o * (1 + chg)
        h = max(o, c) * (1 + rnd.uniform(0.001, 0.008))
        l = min(o, c) * (1 - rnd.uniform(0.001, 0.008))
        cs.append({"ts": open_ts - step * i, "o": o, "h": h, "l": l, "c": c,
                   "confirmed": i > 0})
        px = c
    if last_move is not None and hours < 24:
        cs[1]["c"] = cs[1]["o"] * (1 + last_move / 100)
        cs[1]["h"] = max(cs[1]["o"], cs[1]["c"]) * 1.002
        cs[1]["l"] = min(cs[1]["o"], cs[1]["c"]) * 0.998
        cs[1]["ts"] = now.replace(minute=0, second=0, microsecond=0) \
            - timedelta(hours=1)
        cs[0]["ts"] = now.replace(minute=0, second=0, microsecond=0)
    return cs


def load_events(path="events.json"):
    out = []
    try:
        rows = json.load(open(path, encoding="utf-8"))
    except Exception as e:  # noqa
        print(f"[warn] {path} tidak terbaca ({e})")
        return out
    for r in rows:
        try:
            dt = datetime.fromisoformat(str(r["time"]))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            out.append({"title": str(r["title"]), "dt": dt,
                        "impact": str(r.get("impact", "med")).lower(),
                        "note": str(r.get("note", ""))})
        except Exception as e:  # noqa
            print(f"[warn] event dilewati: {r} ({e})")
    return sorted(out, key=lambda e: e["dt"])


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


def wrap(text, f, maxw):
    lines, cur = [], ""
    for w in str(text).split():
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


def new_img(h):
    img = Image.new("RGB", (W, h), BG)
    return img, ImageDraw.Draw(img)


def to_png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def header(d, title, sub):
    d.text((PAD, 16), WATERMARK, font=font("italic", 20), fill=MUTED)
    d.text((PAD, 46), title, font=font("bold", 44), fill=TXT)
    d.text((PAD, 106), sub, font=font("regular", 26), fill=MUTED)
    return 160


def render_rows(title, subtitle, rows, footer=None):
    """rows: [{label, color, main, sub, main_color(opsional)}] -> PNG bytes."""
    gap = 14
    mf, sf, lf = font("bold", 36), font("regular", 25), font("bold", 20)
    ff = font("regular", 20)
    inner = W - 2 * PAD - 34 - 28
    lay, total = [], 0
    for r in rows:
        ml = wrap(r["main"], mf, inner)[:2]
        sl = wrap(r.get("sub", ""), sf, inner)[:3] if r.get("sub") else []
        h = 22 + 26 + 8 + len(ml) * 46 + (6 + len(sl) * 34 if sl else 0) + 22
        lay.append((r, ml, sl, h))
        total += h + gap
    fl = wrap(footer, ff, W - 2 * PAD)[:3] if footer else []
    img, d = new_img(160 + total + 16 + len(fl) * 28 + 28)
    y = header(d, title, subtitle)
    for r, ml, sl, h in lay:
        d.rounded_rectangle((PAD, y, W - PAD, y + h), radius=18, fill=CARD)
        d.rounded_rectangle((PAD, y + 14, PAD + 10, y + h - 14), radius=5,
                            fill=r["color"])
        x, yy = PAD + 34, y + 22
        d.text((x, yy), r["label"].upper(), font=lf, fill=MUTED)
        yy += 34
        for ln in ml:
            d.text((x, yy), ln, font=mf, fill=r.get("main_color", TXT))
            yy += 46
        if sl:
            yy += 6
            for ln in sl:
                d.text((x, yy), ln, font=sf, fill=MUTED)
                yy += 34
        y += h + gap
    for ln in fl:
        d.text((PAD, y + 6), ln, font=ff, fill=MUTED)
        y += 28
    return to_png(img)


# ------------------------------------------------------------------ TELEGRAM
def resolve_target(topic_key):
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
    t = topics.get(topic_key)
    if isinstance(t, dict):
        t = t.get("thread_id") or t.get("topic") or t.get("id")
    if not chat:
        sys.exit("[error] chat/group tidak ketemu di routes.json")
    return chat, t


def send_photos(images, caption, topic_key):
    chat, thread = resolve_target(topic_key)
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
            files={"photo": (f"rexx_{i + 1}.png", png, "image/png")},
            timeout=60)
        if not r.ok:
            sys.exit(f"[error] Telegram menolak: {r.status_code} {r.text}")
        time.sleep(1)
    print("[ok] terkirim")


def save_or_send(images, caption, topic_key, dry, out_dir, prefix):
    if dry:
        os.makedirs(out_dir, exist_ok=True)
        for i, png in enumerate(images, 1):
            p = os.path.join(out_dir, f"{prefix}_{i}.png")
            with open(p, "wb") as fh:
                fh.write(png)
            print("[dry] tersimpan:", os.path.abspath(p))
        return
    send_photos(images, caption, topic_key)
