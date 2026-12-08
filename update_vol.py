"""Vol Score data for the iPhone app (Satish, 4-Dec-2026).

Run by GitHub Actions (.github/workflows/vol-score.yml) a few times every weekday, no PC needed.
Downloads NIFTY 50 (^NSEI) and India VIX (^INDIAVIX) daily candles from Yahoo Finance and writes data.json:
  - the four numbers known after the close: Nifty close, VIX close, 10-day average range, the day's change;
  - the history table (score -> past days, % big days, middle day's range %), rebuilt every run
    from the last 5 years of days (rolling), with exactly the Vol card's rules.
If Yahoo does not answer, data.json is left as it was (the next run tries again).
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
# the last 5 years only, rolling (Satish, 7-Dec-2026): the table is built from the days since FROM
FROM = (datetime.now(IST).date() - timedelta(days=5 * 365 + 1)).isoformat()
START = (datetime.now(IST).date() - timedelta(days=5 * 365 + 45)).isoformat()   # + a few weeks for the 10-day average
BIG = 0.9                    # big day = high to low 0.9%+ of the previous close


def pts(vix, r10, agap, pmove):
    """The Vol card's four checks -> points (same cut-offs as the desk)."""
    p = 0
    p += 2 if vix >= 18.9 else 1 if vix >= 15.6 else 0
    p += 2 if r10 >= 1.26 else 1 if r10 >= 1.05 else 0
    p += 2 if agap >= 0.6 else 1 if agap >= 0.35 else 0
    p += 1 if pmove >= 1.0 else 0
    return p


def build(N, V):
    """N = [(date, open, high, low, close)] Nifty, oldest first; V = {date: VIX close}.
    -> the data for the app."""
    rng, rows, dates_rows = [], [], []
    for i in range(1, len(N)):
        d, o, h, l, c = N[i]
        pc = N[i - 1][4]
        rng.append(100 * (h - l) / pc)
        if i >= 12 and d >= FROM:
            vix = V.get(N[i - 1][0])
            if vix is None:
                continue
            r10 = sum(rng[-11:-1]) / 10
            pm = abs(100 * (N[i - 1][4] / N[i - 2][4] - 1))
            rows.append((min(pts(vix, r10, abs(100 * (o - pc) / pc), pm), 5), rng[-1], 100 * (h - o) / pc, 100 * (o - l) / pc, c > o))
            dates_rows.append(d)
    tab = []
    for k in range(6):
        g = [r for r in rows if r[0] == k]
        a = sorted(r[1] for r in g)
        if a:
            md = lambda j: round(sorted(r[j] for r in g)[len(g) // 2], 3)
            # score, days, % big days, middle day range %, middle rise above the open %, middle fall below the open %,
            # % closed above the open (the last three added 7-Dec-2026, same as the desk's Vol card)
            tab.append([k, len(a), round(100 * sum(r >= BIG for r in a) / len(a)), round(a[len(a) // 2], 3),
                        md(2), md(3), round(100 * sum(r[4] for r in g) / len(g))])
    # expiry days (8-Dec-2026): days, % big days, middle range %, middle rise / fall from the open %, % closed above the open
    try:
        from update_or30 import expiry_days
        E = expiry_days([r[0] for r in N])
        ex = [r for r, d in zip(rows, dates_rows) if d in E]
        md = lambda j: round(sorted(r[j] for r in ex)[len(ex) // 2], 3)
        exp = [len(ex), round(100 * sum(r[1] >= BIG for r in ex) / len(ex)), md(1), md(2), md(3),
               round(100 * sum(r[4] for r in ex) / len(ex))] if ex else None
    except Exception as e:
        print("expiry stats:", e, file=sys.stderr)
        exp = None
    last = N[-1]
    vix_last = V.get(last[0])
    if vix_last is None:                                   # VIX missing that day: the latest one before it
        older = [d for d in V if d <= last[0]]
        vix_last = V[max(older)] if older else None
    r10 = sum(rng[-10:]) / 10
    return {"asof": last[0], "close": round(last[4], 2), "prev_close": round(N[-2][4], 2),
            "chg": round(last[4] - N[-2][4], 2), "vix": None if vix_last is None else round(vix_last, 2),
            "r10pct": round(r10, 4), "atr": round(r10 / 100 * last[4], 1),
            "tab": tab, "days": len(rows), "from": FROM, "exp": exp}


def fetch():
    import yfinance as yf
    now = datetime.now(IST)
    today = now.date().isoformat()

    def get(sym):
        for k in range(4):
            try:
                df = yf.Ticker(sym).history(start=START, interval="1d", auto_adjust=False)
                if len(df):
                    return df
            except Exception as e:
                print(f"{sym}: {e}", file=sys.stderr)
            time.sleep(10 * (k + 1))
        raise RuntimeError(f"Yahoo gave no data for {sym}")
    n, v = get("^NSEI"), get("^INDIAVIX")
    N = []
    for ts, r in n.iterrows():
        d = ts.date().isoformat()
        if any(x != x for x in (r["Open"], r["High"], r["Low"], r["Close"])) or r["High"] <= 0:
            continue
        if d == today and now.strftime("%H:%M") < "15:45":   # today's candle is not finished yet
            continue
        if N and N[-1][0] == d:
            N[-1] = (d, r["Open"], r["High"], r["Low"], r["Close"])
        else:
            N.append((d, float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"])))
    V = {ts.date().isoformat(): float(r["Close"]) for ts, r in v.iterrows() if r["Close"] == r["Close"] and r["Close"] > 0}
    return N, V


if __name__ == "__main__":
    try:
        N, V = fetch()
        out = build(N, V)
    except Exception as e:
        print(f"Not updated: {e}", file=sys.stderr)
        sys.exit(0)                                        # keep the old data.json
    out["made"] = datetime.now(IST).strftime("%Y-%m-%d %H:%M")
    try:
        old = json.load(open("data.json", encoding="utf-8"))
        if {k: v for k, v in old.items() if k != "made"} == {k: v for k, v in out.items() if k != "made"}:
            print("No change")
            sys.exit(0)
    except Exception:
        pass
    json.dump(out, open("data.json", "w", encoding="utf-8"), indent=1)
    print("data.json:", out["asof"], out["close"], out["vix"], out["atr"], out["chg"])
