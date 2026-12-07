"""Szukanie przyczyn ruchu: newsy, kalendarz makro, wyniki spółek i (opcjonalnie) interpretacja AI.

Darmowe źródła:
- newsy z Yahoo Finance (yfinance) i Google News RSS,
- kalendarz makro z ForexFactory (feed tygodniowy JSON),
- terminy wyników spółek z Yahoo Finance.
AI (opcjonalnie): Claude z wyszukiwarką internetową, gdy ustawiony jest sekret ANTHROPIC_API_KEY
i zmienna AI_MODEL (domyślnie claude-opus-5-5; "none" wyłącza).
"""
import html
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

PL = ZoneInfo("Europe/Warsaw")

import requests

UA = {"User-Agent": "Mozilla/5.0 (skaner-okazji)"}
NOW = datetime.now(timezone.utc)

# Waluty, których dane makro najczęściej ruszają danym instrumentem
CCY = {
    "^GSPC": ["USD"], "^NDX": ["USD"], "^DJI": ["USD"], "^GDAXI": ["EUR"], "^FTSE": ["GBP"],
    "^N225": ["JPY"], "WIG20.WA": ["PLN"], "GC=F": ["USD"], "SI=F": ["USD"], "CL=F": ["USD"],
    "BZ=F": ["USD"], "NG=F": ["USD"],
}
# Lepsze frazy do wyszukiwania newsów niż sam symbol
QUERY = {
    "^GSPC": "S&P 500", "^NDX": "Nasdaq 100", "^DJI": "Dow Jones", "^GDAXI": "DAX index",
    "^FTSE": "FTSE 100", "^N225": "Nikkei 225", "WIG20.WA": "WIG20 GPW", "GC=F": "gold price",
    "SI=F": "silver price", "CL=F": "oil price WTI", "BZ=F": "Brent crude", "NG=F": "natural gas price",
    "BTC-USD": "Bitcoin", "ETH-USD": "Ethereum", "SOL-USD": "Solana crypto", "XRP-USD": "XRP crypto",
}


def currencies(sym):
    if sym in CCY:
        return CCY[sym]
    m = re.match(r"^([A-Z]{3})([A-Z]{3})=X$", sym)
    if m:
        return [m.group(1), m.group(2)]
    return ["USD"]


def query_for(sym, name):
    if sym in QUERY:
        return QUERY[sym]
    m = re.match(r"^([A-Z]{3})([A-Z]{3})=X$", sym)
    if m:
        return f"{m.group(1)}/{m.group(2)} forex"
    return f"{name} stock"


# ---------- newsy ----------
def yahoo_news(sym, hours=48):
    out = []
    try:
        import yfinance as yf
        for n in (yf.Ticker(sym).news or [])[:15]:
            c = n.get("content", n)
            title = c.get("title")
            url = (c.get("canonicalUrl") or {}).get("url") or c.get("link")
            src = (c.get("provider") or {}).get("displayName") or c.get("publisher", "")
            ts = c.get("pubDate") or c.get("providerPublishTime")
            if isinstance(ts, (int, float)):
                t = datetime.fromtimestamp(ts, timezone.utc)
            else:
                t = datetime.fromisoformat(str(ts).replace("Z", "+00:00")) if ts else None
            if title and url and (t is None or NOW - t < timedelta(hours=hours)):
                out.append({"title": title, "url": url, "source": src, "time": t})
    except Exception as e:
        print(f"! news Yahoo {sym}: {e}")
    return out


def google_news(q, hours=48):
    out = []
    try:
        url = f"https://news.google.com/rss/search?q={quote_plus(q)}+when:2d&hl=en-US&gl=US&ceid=US:en"
        root = ET.fromstring(requests.get(url, headers=UA, timeout=20).content)
        for it in root.iter("item"):
            title = html.unescape(it.findtext("title") or "")
            src = it.findtext("source") or ""
            pub = it.findtext("pubDate")
            t = datetime.strptime(pub, "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc) if pub else None
            if t and NOW - t > timedelta(hours=hours):
                continue
            out.append({"title": title, "url": it.findtext("link"), "source": src, "time": t})
            if len(out) >= 8:
                break
    except Exception as e:
        print(f"! news Google {q}: {e}")
    return out


# ---------- kalendarz makro ----------
_CAL = None


def calendar():
    global _CAL
    if _CAL is None:
        try:
            _CAL = requests.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json",
                                headers=UA, timeout=20).json()
        except Exception as e:
            print(f"! kalendarz: {e}")
            _CAL = []
    return _CAL


def macro_events(sym, back_h=24, ahead_h=24):
    ccy = set(currencies(sym))
    out = []
    for e in calendar():
        if e.get("country") not in ccy or e.get("impact") not in ("High", "Medium"):
            continue
        try:
            t = datetime.fromisoformat(e["date"]).astimezone(timezone.utc)
        except Exception:
            continue
        if -timedelta(hours=back_h) <= t - NOW <= timedelta(hours=ahead_h):
            out.append({"title": e.get("title"), "country": e.get("country"), "impact": e.get("impact"),
                        "time": t, "forecast": e.get("forecast"), "previous": e.get("previous"),
                        "actual": e.get("actual")})
    return sorted(out, key=lambda x: x["time"])


def earnings(sym):
    if "=" in sym or sym.startswith("^") or "-USD" in sym or "." in sym:
        return None
    try:
        import yfinance as yf
        cal = yf.Ticker(sym).calendar or {}
        for d in cal.get("Earnings Date", []) or []:
            d = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
            if abs((d - NOW).days) <= 3:
                return d
    except Exception as e:
        print(f"! wyniki {sym}: {e}")
    return None


def gather(sym, name):
    news = yahoo_news(sym) + google_news(query_for(sym, name))
    seen, uniq = set(), []
    for n in news:
        k = n["title"].lower()[:60]
        if k not in seen:
            seen.add(k)
            uniq.append(n)
    uniq.sort(key=lambda n: n["time"] or NOW - timedelta(days=9), reverse=True)
    return {"news": uniq[:8], "macro": macro_events(sym), "earnings": earnings(sym)}


# ---------- interpretacja AI ----------
SYSTEM = (
    "Jesteś analitykiem rynków. Wyjaśniasz po polsku, skąd wziął się konkretny ruch ceny. "
    "Opieraj się wyłącznie na źródłach: dostarczonych nagłówkach, kalendarzu i wynikach wyszukiwania. "
    "Jeśli nie ma jednoznacznej przyczyny, napisz to wprost i nie zgaduj. "
    "Format odpowiedzi (zwykły tekst, bez markdown, maks. 600 znaków):\n"
    "Przyczyna: 1-2 zdania.\n"
    "Pewność: wysoka, średnia albo niska, z krótkim uzasadnieniem.\n"
    "Na co uważać: 1 zdanie (np. nadchodzące dane, sprzeczne sygnały).\n"
    "Źródła: 1-3 linki, z których faktycznie korzystasz.\n"
    "Nie dawaj rekomendacji kupna ani sprzedaży."
)


def ai_explain(sym, name, iv, res, ctx):
    model = os.getenv("AI_MODEL", "claude-opus-5-5")
    if model == "none" or not os.getenv("ANTHROPIC_API_KEY"):
        return None
    import anthropic
    client = anthropic.Anthropic()
    news = "\n".join(f"- {n['title']} ({n['source']}, {n['time']:%Y-%m-%d %H:%M} UTC) {n['url']}"
                     if n["time"] else f"- {n['title']} ({n['source']}) {n['url']}" for n in ctx["news"]) or "brak"
    macro = "\n".join(f"- {e['time']:%Y-%m-%d %H:%M} UTC {e['country']} {e['title']} (waga {e['impact']}, "
                      f"prognoza {e['forecast']}, poprzednio {e['previous']})" for e in ctx["macro"]) or "brak"
    prompt = (
        f"Instrument: {name} ({sym}), interwał {iv}. Teraz: {NOW:%Y-%m-%d %H:%M} UTC.\n"
        f"Cena {res['price']:.5g}, zmiana ostatniej zamkniętej świecy {res['chg']:+.2f}%, RSI {res['rsi']:.0f}.\n"
        f"Sygnały: {'; '.join(res['sig'])}.\n\n"
        f"Nagłówki z ostatnich 48 h:\n{news}\n\nKalendarz makro (±24 h):\n{macro}\n"
    )
    if ctx["earnings"]:
        prompt += f"Wyniki spółki: {ctx['earnings']:%Y-%m-%d}\n"
    prompt += "\nSprawdź w wyszukiwarce, co w ostatnich godzinach mogło wywołać ten ruch, i odpowiedz w ustalonym formacie."

    kwargs = dict(
        model=model, max_tokens=4000, system=SYSTEM,
        tools=[{"type": "web_search_20260318", "name": "web_search", "max_uses": 3}],
    )
    if model.startswith(("claude-opus-5", "claude-fable", "claude-sonnet-5-5")):
        kwargs.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                      output_config={"effort": "medium"})
    messages = [{"role": "user", "content": prompt}]
    try:
        for _ in range(4):
            r = client.beta.messages.create(messages=messages, **kwargs)
            if r.stop_reason == "pause_turn":
                messages = [messages[0], {"role": "assistant", "content": r.content}]
                continue
            break
        if r.stop_reason == "refusal":
            return None
        text = "".join(b.text for b in r.content if b.type == "text").strip()
        return text or None
    except anthropic.APIError as e:
        print(f"! AI {sym}: {e}")
        return None


def format_context(ctx, max_news=3):
    """Kontekst jako HTML dla Telegrama (tytuły newsów jako linki)."""
    esc = html.escape
    lines = []
    for e in ctx["macro"][:3]:
        when = "było" if e["time"] <= NOW else "będzie"
        act = f", wynik {esc(str(e['actual']))}" if e.get("actual") else ""
        lines.append(f"🗓 {e['time'].astimezone(PL):%d.%m %H:%M} ({when}): {esc(e['country'])} {esc(e['title'])} "
                     f"[{'ważne' if e['impact'] == 'High' else 'średnie'}]{act}")
    if ctx["earnings"]:
        lines.append(f"🗓 Wyniki kwartalne spółki: {ctx['earnings']:%d.%m}")
    for n in ctx["news"][:max_news]:
        title = re.sub(r"\s+-\s+[^-]+$", "", n["title"]) if n["source"] and n["title"].endswith(n["source"]) else n["title"]
        lines.append(f'📰 <a href="{esc(n["url"], quote=True)}">{esc(title)}</a> ({esc(n["source"])})')
    return "\n".join(lines)
