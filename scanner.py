"""Skaner okazji rynkowych - wersja do uruchamiania w chmurze (GitHub Actions).

Pobiera notowania z Yahoo Finance (bez klucza), liczy sygnały i wysyła
nowe okazje na wybrany kanał (Telegram, WhatsApp przez CallMeBot/TextMeBot, e-mail).
Konfiguracja przez zmienne środowiskowe (w GitHubie: Settings > Secrets and variables > Actions).
"""
import html
import json
import re
import os
import smtplib
import sys
from email.mime.text import MIMEText
from pathlib import Path

import numpy as np
import pandas as pd
import requests

import chart
import context

ROOT = Path(__file__).parent
STATE = ROOT / "state.json"
STATE_DATA = {}

INTERVALS = [s.strip() for s in os.getenv("INTERVALS", "1h,1d").split(",") if s.strip()]
MIN_SCORE = int(os.getenv("MIN_SCORE", "5"))
CHANNEL = os.getenv("CHANNEL", "telegram").lower()

# yfinance: interwał -> (interwał pobierania, okres, reguła resamplingu)
IV = {
    "15m": ("15m", "30d", None),
    "1h": ("60m", "60d", None),
    "4h": ("60m", "120d", "4h"),
    "1d": ("1d", "2y", None),
}
NAMES_IV = {"15m": "15 min", "1h": "1 h", "4h": "4 h", "1d": "1 dzień"}


# ---------- lista instrumentów ----------
def load_watchlist():
    out = []
    for line in (ROOT / "watchlist.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        sym, _, name = line.partition(";")
        out.append((sym.strip(), (name or sym).strip()))
    return out


# ---------- wskaźniki ----------
def rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


def atr(df, n=14):
    pc = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - pc).abs(), (df["Low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def analyze(df):
    """Zwraca dict z wynikiem i listą sygnałów dla ostatniej świecy."""
    c, h, l = df["Close"], df["High"], df["Low"]
    v = df["Volume"] if "Volume" in df else pd.Series(0, index=df.index)
    last, prev = c.iloc[-1], c.iloc[-2]
    chg = (last - prev) / prev * 100
    sig, score = [], 0

    a = atr(df).iloc[-2]
    has_vol = v.iloc[-21:].gt(0).sum() >= 15          # FX w Yahoo nie ma wolumenu
    av = v.iloc[-21:-1].mean() if has_vol else 0
    vr = v.iloc[-1] / av if av > 0 else 0               # wolumen ostatniej świecy / średnia 20
    vol_used = False

    hi20, lo20 = h.iloc[-21:-1].max(), l.iloc[-21:-1].min()
    if last > hi20 or last < lo20:
        up = last > hi20
        arrow, word = ("🟢", "w górę") if up else ("🔴", "w dół")
        if has_vol:
            if vr >= 1.5:
                sig.append(f"{arrow} wybicie {word} + wolumen ×{pl(vr, 1)}"); score += 5
                vol_used = True
            else:
                sig.append(f"⚪ wybicie {word}, słaby wolumen ×{pl(vr, 1)}"); score += 1
        else:
            body = abs(last - df["Open"].iloc[-1])
            if a and body >= a:
                sig.append(f"{arrow} wybicie {word}, silna świeca"); score += 3
            else:
                sig.append(f"⚪ wybicie {word}, słaba świeca"); score += 1

    move = abs(last - prev)
    if a and move > 2 * a:
        big = move > 3 * a
        sig.append(f"{'🟢' if chg > 0 else '🔴'} {'bardzo duży' if big else 'duży'} ruch, {pl(move / a, 1)}× norma")
        score += 3 if big else 2

    if has_vol and not vol_used and vr > 2:
        sig.append(f"📊 wolumen ×{pl(vr, 1)} średniej"); score += 2

    r = rsi(c).iloc[-1]
    if r < 30:
        sig.append(f"🟢 RSI {r:.0f}, wyprzedanie"); score += 2
    elif r > 70:
        sig.append(f"🔴 RSI {r:.0f}, wykupienie"); score += 2

    e20, e50 = c.ewm(span=20, adjust=False).mean(), c.ewm(span=50, adjust=False).mean()
    diff = np.sign(e20 - e50)
    for i in range(1, 4):
        if diff.iloc[-i] != diff.iloc[-i - 1] and diff.iloc[-i - 1] != 0:
            sig.append("🟢 trend w górę, EMA 20 nad 50" if diff.iloc[-i] > 0 else "🔴 trend w dół, EMA 20 pod 50")
            score += 2
            break

    if len(c) >= 120:
        m, s = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
        bw = (4 * s / m).iloc[-100:]
        if bw.iloc[-1] <= bw.min() * 1.0001:
            sig.append("⚪ cisza przed ruchem (ściśnięcie)"); score += 1

    return {"price": float(last), "chg": float(chg), "rsi": float(r), "score": score, "sig": sig,
            "bar": str(df.index[-1])}


# ---------- dane ----------
DUR = {"15m": pd.Timedelta(minutes=15), "1h": pd.Timedelta(hours=1), "4h": pd.Timedelta(hours=4), "1d": pd.Timedelta(days=1)}


def drop_unfinished(df, iv):
    """Usuwa świecę, która jeszcze się nie zamknęła (jej wolumen i zamknięcie są niepełne)."""
    if df.empty:
        return df
    t = df.index[-1]
    t = t.tz_convert("UTC") if t.tzinfo else t.tz_localize("UTC")
    return df.iloc[:-1] if t + DUR[iv] > pd.Timestamp.now(tz="UTC") else df

def fetch(symbols, iv):
    import yfinance as yf
    yiv, period, rule = IV[iv]
    raw = yf.download(symbols, period=period, interval=yiv, group_by="ticker",
                      auto_adjust=True, progress=False, threads=True)
    out = {}
    for s in symbols:
        try:
            df = raw[s] if isinstance(raw.columns, pd.MultiIndex) else raw
            df = df.dropna(subset=["Close"])
            if rule:
                df = df.resample(rule).agg({"Open": "first", "High": "max", "Low": "min",
                                            "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
            df = drop_unfinished(df, iv)
            if len(df) >= 60:
                out[s] = df
        except Exception as e:  # brak danych dla symbolu
            print(f"! {s}: {e}", file=sys.stderr)
    return out


def telegram_chat(tok):
    """ID czatu z sekretu, ze state.json albo z ostatniej wiadomości do bota (/start)."""
    chat = os.getenv("TELEGRAM_CHAT_ID") or STATE_DATA.get("_telegram_chat")
    if chat:
        return chat
    try:
        upd = requests.get(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=20).json().get("result", [])
        for u in reversed(upd):
            m = u.get("message") or {}
            if m.get("chat", {}).get("id"):
                STATE_DATA["_telegram_chat"] = str(m["chat"]["id"])
                return STATE_DATA["_telegram_chat"]
    except Exception as e:
        print(f"! Telegram getUpdates: {e}")
    return None


# ---------- powiadomienia ----------
def send(text):
    if CHANNEL != "telegram":
        text = re.sub(r"<[^>]+>", "", html.unescape(text)) if "<" in text else text
    if CHANNEL == "telegram":
        tok = os.getenv("TELEGRAM_TOKEN")
        if not tok:
            print("! Brak sekretu TELEGRAM_TOKEN - powiadomienie pominięte"); return
        chat = telegram_chat(tok)
        if not chat:
            print("! Nie znam jeszcze czatu - napisz /start do swojego bota"); return
        r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                          data={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}, timeout=20)
    elif CHANNEL == "callmebot":
        r = requests.get("https://api.callmebot.com/whatsapp.php",
                         params={"phone": os.environ["WHATSAPP_PHONE"], "text": text,
                                 "apikey": os.environ["CALLMEBOT_APIKEY"]}, timeout=30)
    elif CHANNEL == "textmebot":
        r = requests.get("https://api.textmebot.com/send.php",
                         params={"recipient": os.environ["WHATSAPP_PHONE"], "text": text,
                                 "apikey": os.environ["TEXTMEBOT_APIKEY"]}, timeout=30)
    elif CHANNEL == "email":
        msg = MIMEText(text, "plain", "utf-8")
        msg["Subject"] = "Skaner: nowe okazje"
        msg["From"] = os.environ["SMTP_USER"]
        msg["To"] = os.environ["EMAIL_TO"]
        with smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), 465) as s:
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
        return
    elif CHANNEL == "none":
        return
    else:
        raise SystemExit(f"Nieznany kanał: {CHANNEL}")
    r.raise_for_status()


def send_photo(png, caption):
    """Wykres jako zdjęcie (tylko Telegram; inne kanały pomijają obrazek)."""
    if CHANNEL != "telegram" or not os.getenv("TELEGRAM_TOKEN"):
        return False
    tok = os.environ["TELEGRAM_TOKEN"]
    chat = telegram_chat(tok)
    if not chat:
        return False
    r = requests.post(f"https://api.telegram.org/bot{tok}/sendPhoto",
                      data={"chat_id": chat, "caption": caption[:1000], "parse_mode": "HTML"},
                      files={"photo": ("wykres.png", png, "image/png")}, timeout=30)
    r.raise_for_status()
    return True


def pl(x, n=2):
    """Liczba po polsku: przecinek dziesiętny, spacja tysięcy."""
    return f"{x:,.{n}f}".replace(",", " ").replace(".", ",")


def fmt_price(p):
    return pl(p, 2) if p >= 100 else f"{p:.5g}".replace(".", ",")


def main():
    wl = load_watchlist()
    names = dict(wl)
    state = STATE_DATA
    state.update(json.loads(STATE.read_text()) if STATE.exists() else {})
    hits, all_res = [], []
    for iv in INTERVALS:
        data = fetch([s for s, _ in wl], iv)
        missing = [s for s, _ in wl if s not in data]
        print(f"{iv}: pobrano {len(data)}/{len(wl)} instrumentów" + (f", brak: {', '.join(missing)}" if missing else ""))
        for s, df in data.items():
            res = analyze(df)
            res["df"] = df
            print(f"  {s:10} {iv:3} {res['score']} pkt  {'; '.join(res['sig'])}")
            key = f"{s}|{iv}"
            if res["score"] >= MIN_SCORE and state.get(key) != res["bar"]:
                state[key] = res["bar"]
                hits.append((res["score"], s, iv, res))
            all_res.append((res["score"], s, iv, res))
    hits.sort(key=lambda x: -x[0])
    if CHANNEL == "telegram" and os.getenv("TELEGRAM_TOKEN") and not state.get("_welcome"):
        if telegram_chat(os.environ["TELEGRAM_TOKEN"]):
            send(f"✅ Skaner podłączony. Będę tu wysyłać okazje od {MIN_SCORE} pkt na interwałach: {', '.join(NAMES_IV[i] for i in INTERVALS)}.")
            state["_welcome"] = "1"
        else:
            print("! Telegram: nie znam jeszcze czatu - otwórz swojego bota i kliknij Start")
    for score, s, iv, r in hits:
        print(f"OKAZJA {s} {iv} {score} pkt: {'; '.join(r['sig'])}")

    prefix = ""
    out, out_photo = send, send_photo
    if os.getenv("TEST_CONTEXT") == "true":          # test: kontekst dla 2 najmocniejszych, bez wysyłania
        hits = sorted(all_res, key=lambda x: -x[0])[:2]
        out = lambda text: print("----- WIADOMOŚĆ -----\n" + text)
        out_photo = lambda png, cap: (Path("/tmp/wykres.png").write_bytes(png), print("[wykres]", cap))[0] and False
    if os.getenv("TEST_SEND") == "true":             # test: wyślij 1 najmocniejszy jako TEST
        hits = sorted(all_res, key=lambda x: -x[0])[:1]
        prefix = "🧪 <b>TEST - przykładowa wiadomość, nie prawdziwy alert</b>\n\n"

    ai_max = int(os.getenv("AI_MAX", "3"))
    for i, (score, s, iv, r) in enumerate(hits[:10]):
        ctx = context.gather(s, names[s])
        why = context.ai_explain(s, names[s], iv, r, ctx) if i < ai_max else None
        head = (f"{prefix}📈 <b>{html.escape(names[s])}</b> | {NAMES_IV[iv]}\n\n"
                f"Cena: {fmt_price(r['price'])}\n"
                f"Zmiana: {'+' if r['chg'] >= 0 else ''}{pl(r['chg'])}%\n"
                f"Siła: {score} pkt\n\n"
                "<b>Sygnały</b>\n" + "\n".join(html.escape(x) for x in r["sig"]))
        parts = []
        if why:
            parts.append(why)
        extra = context.format_context(ctx, max_news=1 if why else 3)
        if extra:
            parts.append("<b>Kontekst</b>\n" + extra)
        parts.append("<i>To sygnał, nie rekomendacja.</i>")
        body = "\n\n".join(parts)
        photo_ok = False
        try:
            png = chart.render(r["df"], f"{names[s]} ({s}) - {NAMES_IV[iv]}")
            photo_ok = out_photo(png, head)
        except Exception as e:
            print(f"! wykres {s}: {e}")
        out(((prefix + body) if photo_ok else (head + "\n\n" + body))[:4000])
    STATE.write_text(json.dumps(state, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
