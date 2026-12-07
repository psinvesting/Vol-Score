"""OR30 data for the iPhone app (Satish, 7-Dec-2026) — the first 30 minutes (09:15-09:45), same rules as the desk.

Run by GitHub Actions (.github/workflows/vol-score.yml) on weekdays, no PC needed.
Downloads NIFTY 50 (^NSEI) 15-minute candles from Yahoo Finance (Yahoo keeps only the last 60 days of them) and:
  - saves every finished day's numbers in or30_days.json, so the history keeps growing past Yahoo's 60 days;
  - writes or30.json for the app: today's 09:15-09:45 high, low, open and 09:45 price (once 09:45 has passed),
    yesterday's close, and the two history tables rebuilt every run:
      size  - first-30-minute range (% of the open): under 0.36% / 0.36-0.54% / 0.54%+ -> past days, % big days
              (day high - day low 0.9%+ of the previous close), middle day's range %, middle move beyond the 30 min;
      side  - where the 09:45 price sits in the 09:15-09:45 range (bottom / middle / top third) -> past days,
              % broke the 09:45 high first, % broke the 09:45 low first, % closed above the open,
              middle move above the 09:45 high and below the 09:45 low (% of the previous close).
If Yahoo does not answer, the files are left as they were (the next run tries again).
"""
import json
import sys
import time
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
BIG = 0.9                     # big day = day high - day low 0.9%+ of the previous close (same as Vol)
CUTS = (0.36, 0.54)           # the desk's OR30 bands
DAYS_FILE, OUT_FILE = "or30_days.json", "or30.json"


def band(orp):
    return 0 if orp < CUTS[0] else 1 if orp < CUTS[1] else 2


def pos(p, hi, lo):
    """0 bottom third, 1 middle, 2 top third of the 09:15-09:45 range."""
    f = (p - lo) / (hi - lo) if hi > lo else 0.5
    return 2 if f >= 2 / 3 else 0 if f <= 1 / 3 else 1


def day_row(B, pc):
    """B = a finished day's 15-minute candles [(hh:mm, o, h, l, c)], pc = previous close -> the saved numbers."""
    o0 = B[0][1]
    orh, orl = max(B[0][2], B[1][2]), min(B[0][3], B[1][3])
    first = None                                  # which side of the 30-min range broke first after 09:45
    for b in B[2:]:
        u, w = b[2] > orh, b[3] < orl
        if u or w:
            first = "both" if u and w else "up" if u else "dn"
            break
    return {"o": o0, "orh": orh, "orl": orl, "c45": B[1][4], "dh": max(b[2] for b in B), "dl": min(b[3] for b in B),
            "c": B[-1][4], "first": first, "pc": pc}


def tables(DAYS):
    rows = []
    for d, r in sorted(DAYS.items()):
        pc = r["pc"]
        rows.append({"orp": 100 * (r["orh"] - r["orl"]) / r["o"], "rng": 100 * (r["dh"] - r["dl"]) / pc,
                     "ext": 100 * (max(r["dh"] - r["orh"], 0) + max(r["orl"] - r["dl"], 0)) / pc,
                     "up": 100 * max(r["dh"] - r["orh"], 0) / pc, "dn": 100 * max(r["orl"] - r["dl"], 0) / pc,
                     "pos": pos(r["c45"], r["orh"], r["orl"]), "first": r["first"], "co": r["c"] > r["o"]})
    med = lambda a, k: round(sorted(x[k] for x in a)[len(a) // 2], 3)
    size, side = [], []
    for b in range(3):
        a = [x for x in rows if band(x["orp"]) == b]
        size.append([b, len(a), round(100 * sum(x["rng"] >= BIG for x in a) / len(a)), med(a, "rng"), med(a, "ext")]
                    if a else [b, 0, None, None, None])
    for q in range(3):
        a = [x for x in rows if x["pos"] == q]
        pc_ = lambda f: round(100 * sum(1 for x in a if f(x)) / len(a))
        side.append([q, len(a), pc_(lambda x: x["first"] == "up"), pc_(lambda x: x["first"] == "dn"), pc_(lambda x: x["co"]),
                     med(a, "up"), med(a, "dn")] if a else [q, 0, None, None, None, None, None])
    return size, side, len(rows)


def update(C15, DC, DAYS, now):
    """C15 = {date: [(hh:mm, o, h, l, c)]} 15-minute candles, DC = {date: daily close}, DAYS = saved days
    -> (DAYS with the finished days added, the app's or30.json)."""
    today, hm = now.date().isoformat(), now.strftime("%H:%M")
    dates = sorted(DC)
    prevc = {dates[i]: DC[dates[i - 1]] for i in range(1, len(dates))}
    for d, B in C15.items():
        done = d < today or hm >= "15:45"
        if done and len(B) >= 24 and B[0][0] == "09:15" and B[1][0] == "09:30" and d in prevc:
            DAYS[d] = day_row(B, prevc[d])
    size, side, n = tables(DAYS)
    pc_today = DC[max(x for x in dates if x < today)] if any(x < today for x in dates) else None
    out = {"cuts": CUTS, "big": BIG, "size": size, "side": side, "days": n,
           "from": min(DAYS) if DAYS else None, "to": max(DAYS) if DAYS else None, "today": None}
    B = C15.get(today, [])
    if now.weekday() < 5 and hm >= "09:45" and len(B) >= 2 and B[0][0] == "09:15" and B[1][0] == "09:30" and pc_today:
        out["today"] = {"date": today, "pc": round(pc_today, 2), "o": round(B[0][1], 2),
                        "orh": round(max(B[0][2], B[1][2]), 2), "orl": round(min(B[0][3], B[1][3]), 2),
                        "p945": round(B[1][4], 2)}
    return DAYS, out


def fetch():
    import yfinance as yf

    def get(**kw):
        for k in range(4):
            try:
                df = yf.Ticker("^NSEI").history(auto_adjust=False, **kw)
                if len(df):
                    return df
            except Exception as e:
                print(f"^NSEI {kw}: {e}", file=sys.stderr)
            time.sleep(10 * (k + 1))
        raise RuntimeError(f"Yahoo gave no ^NSEI data for {kw}")
    m, d = get(period="60d", interval="15m"), get(period="6mo", interval="1d")
    C15 = {}
    for ts, r in m.iterrows():
        ts = ts.tz_convert("Asia/Kolkata") if ts.tzinfo else ts
        hmv = ts.strftime("%H:%M")
        if hmv < "09:15" or hmv > "15:29" or any(x != x for x in (r["Open"], r["High"], r["Low"], r["Close"])) or r["High"] <= 0:
            continue
        C15.setdefault(ts.date().isoformat(), []).append((hmv, float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"])))
    for k in C15:
        C15[k].sort()
    DC = {ts.date().isoformat(): float(r["Close"]) for ts, r in d.iterrows() if r["Close"] == r["Close"] and r["Close"] > 0}
    return C15, DC


if __name__ == "__main__":
    now = datetime.now(IST)
    try:
        DAYS = json.load(open(DAYS_FILE, encoding="utf-8"))
    except Exception:
        DAYS = {}
    try:
        C15, DC = fetch()
        today = now.date().isoformat()
        if now.strftime("%H:%M") < "15:45":
            DC.pop(today, None)                      # today's daily close is not final yet
        DAYS, out = update(C15, DC, DAYS, now)
    except Exception as e:
        print(f"OR30 not updated: {e}", file=sys.stderr)
        sys.exit(0)
    json.dump(DAYS, open(DAYS_FILE, "w", encoding="utf-8"), indent=0, sort_keys=True)
    out["made"] = now.strftime("%Y-%m-%d %H:%M")
    json.dump(out, open(OUT_FILE, "w", encoding="utf-8"), indent=1)
    print("or30.json:", out["days"], "days", out["from"], "->", out["to"], "today:", out["today"])
