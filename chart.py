"""Wykres do alertu: świece, EMA 20/50, poziomy wybicia z 20 świec i wolumen."""
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

BG, INK, MUT = "#1a0f1f", "#f6eef8", "#b7a6bd"
UP, DN, E20, E50, LVL = "#7fd6a8", "#ff8fa3", "#f6eef8", "#8f7aa8", "#ffd27f"


def render(df, title, n=80):
    d = df.iloc[-n:]
    c = df["Close"]
    e20 = c.ewm(span=20, adjust=False).mean().iloc[-n:]
    e50 = c.ewm(span=50, adjust=False).mean().iloc[-n:]
    hi20 = df["High"].iloc[-21:-1].max()
    lo20 = df["Low"].iloc[-21:-1].min()
    has_vol = (d["Volume"] > 0).sum() > n // 2 if "Volume" in d else False

    fig = plt.figure(figsize=(9, 5.4), dpi=120, facecolor=BG)
    gs = fig.add_gridspec(4 if has_vol else 1, 1, hspace=0.05)
    ax = fig.add_subplot(gs[:3] if has_vol else gs[0])
    for a in [ax]:
        a.set_facecolor(BG)
    x = range(len(d))
    w = 0.65
    for i, (o, h, l, cl) in enumerate(zip(d["Open"], d["High"], d["Low"], d["Close"])):
        col = UP if cl >= o else DN
        ax.vlines(i, l, h, color=col, linewidth=0.9)
        ax.add_patch(Rectangle((i - w / 2, min(o, cl)), w, max(abs(cl - o), (h - l) * 0.01 or 1e-9),
                               color=col, linewidth=0))
    ax.plot(x, e20.values, color=E20, linewidth=1.1, label="EMA 20")
    ax.plot(x, e50.values, color=E50, linewidth=1.6, label="EMA 50")
    start = len(d) - 21
    ax.hlines([hi20, lo20], start, len(d) - 1, colors=LVL, linestyles="--", linewidth=1, label="zakres 20 świec")
    last = d["Close"].iloc[-1]
    ax.annotate(f"{last:.5g}", xy=(len(d) - 1, last), xytext=(6, 0), textcoords="offset points",
                color=INK, fontsize=9, va="center", fontweight="bold")
    ax.set_xlim(-1, len(d) + 4)
    ax.set_title(title, color=INK, fontsize=12, loc="left", pad=8)
    ax.legend(loc="upper left", fontsize=8, facecolor=BG, edgecolor=MUT, labelcolor=INK)
    ax.tick_params(colors=MUT, labelsize=8)
    ax.grid(color="#3a2840", linewidth=0.5)
    for s in ax.spines.values():
        s.set_color("#3a2840")

    daily = all(getattr(t, "hour", 0) == 0 and getattr(t, "minute", 0) == 0 for t in d.index)
    fmt = "%d.%m.%y" if daily else "%d.%m %H:%M"
    labels = [t.strftime(fmt) if hasattr(t, "strftime") else str(t) for t in d.index]
    ticks = list(range(0, len(d), max(1, len(d) // 6)))
    if has_vol:
        ax.set_xticks([])
        av = fig.add_subplot(gs[3], sharex=ax)
        av.set_facecolor(BG)
        cols = [UP if cl >= o else DN for o, cl in zip(d["Open"], d["Close"])]
        av.bar(x, d["Volume"].values, color=cols, width=w)
        av.plot(x, d["Volume"].rolling(20).mean().values, color=LVL, linewidth=1)
        av.tick_params(colors=MUT, labelsize=8)
        av.yaxis.set_visible(False)
        av.text(0.005, 0.92, "wolumen i średnia 20", transform=av.transAxes, color=MUT, fontsize=8, va="top")
        for s in av.spines.values():
            s.set_color("#3a2840")
        av.set_xticks(ticks, [labels[i] for i in ticks])
        ax.tick_params(labelbottom=False)
    else:
        ax.set_xticks(ticks, [labels[i] for i in ticks])

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=BG, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()
