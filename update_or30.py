"""OR30 data — the first 30 minutes (09:15-09:45) — shared by the desk and the iPhone app (Satish, 7-Dec-2026).

ONE set of rules for both, so the desk's OR30 card and the app give the same numbers:
  - day_row()  : a finished day's 15-minute candles -> the 9 numbers kept for it;
  - tables()   : the kept days -> the "size" and "side" history tables;
  - KEEP_DAYS  : the last 5 years only; older days are dropped every time the file is saved.

The kept days live in or30_days.json, one short line per day (about 90 bytes), so 5 years is about 115 KB —
far below GitHub's limits (warning at 50 MB, refused at 100 MB) and it never grows past 5 years.
  desk   : web/server.py fills it from Zerodha (5 years once, then every finished day) -> D:\\...\\or30_days.json
  GitHub : this file, run by Actions, adds every finished day from Yahoo (Yahoo keeps only 60 days of 15-minute
           candles, so the 5 years come from the desk's file, uploaded once) and writes or30.json for the app:
           today's 09:15-09:45 high, low, open and 09:45 price once 09:45 has passed, plus the two tables:
      size - first-30-minute range (% of the open): under 0.36% / 0.36-0.54% / 0.54%+ -> days, % big days
             (day high - day low 0.9%+ of the previous close), middle day range %, middle move beyond the 30 min %,
             % of days that went 100+ pts past the 09:45 high or low;
      side - where the 09:45 price sits in the 09:15-09:45 range (bottom / middle / top third) -> days,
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
CUTS = (0.36, 0.54)           # the OR30 size bands
KEEP_DAYS = 5 * 365 + 1       # keep the last 5 years only
DAYS_FILE, OUT_FILE = "or30_days.json", "or30.json"
# Nifty weekly expiry weekday, by period (Satish, 8-Dec-2026): Thursday until 28-Aug-2025, Tuesday from 1-Sep-2025.
# If NSE moves it again, add one line here, e.g. ("2027-04-01", 3) for Thursday (0 = Monday ... 4 = Friday).
EXPIRY_ERAS = [("2000-01-01", 3), ("2025-09-01", 1)]
# one kept day = [open, 09:45 high, 09:45 low, price at 09:45, day high, day low, close, side broken first, previous close]
O, ORH, ORL, C45, DH, DL, C, FIRST, PC = range(9)


def band(orp):
    return 0 if orp < CUTS[0] else 1 if orp < CUTS[1] else 2


def pos(p, hi, lo):
    """0 bottom third, 1 middle, 2 top third of the 09:15-09:45 range."""
    f = (p - lo) / (hi - lo) if hi > lo else 0.5
    return 2 if f >= 2 / 3 else 0 if f <= 1 / 3 else 1


def day_row(B, pc):
    """B = a finished day's 15-minute candles [(hh:mm, o, h, l, c)] from 09:15, pc = previous close -> the kept day."""
    orh, orl = max(B[0][2], B[1][2]), min(B[0][3], B[1][3])
    first = None                                  # which side of the 30-min range broke first after 09:45
    for b in B[2:]:
        u, w = b[2] > orh, b[3] < orl
        if u or w:
            first = "both" if u and w else "up" if u else "dn"
            break
    r = lambda v: round(float(v), 2)
    return [r(B[0][1]), r(orh), r(orl), r(B[1][4]), r(max(b[2] for b in B)), r(min(b[3] for b in B)), r(B[-1][4]), first, r(pc)]


def expiry_weekday(d):
    wd = EXPIRY_ERAS[0][1]
    for since, w in EXPIRY_ERAS:
        if str(d)[:10] >= since:
            wd = w
    return wd


def expiry_days(trading_dates):
    """The expiry days among trading dates: in each week the expiry weekday, or the last trading day before it when
    it is a holiday."""
    from collections import defaultdict
    weeks = defaultdict(list)
    for d in trading_dates:
        x = datetime.fromisoformat(str(d)[:10]).date()
        weeks[x - timedelta(days=x.weekday())].append(x)
    out = set()
    for mon, days in weeks.items():
        wd = expiry_weekday(mon + timedelta(days=4))
        c = [x for x in days if x.weekday() <= wd]
        if c:
            out.add(max(c).isoformat())
    return out


def expiry_tables(DAYS):
    """The direction table on expiry days only (8-Dec-2026): [pos, days, % high first, % low first, % up close,
    move above the high %, move below the low %] for bottom / middle / top third."""
    E = expiry_days(DAYS.keys())
    _size, side, n = tables({d: r for d, r in DAYS.items() if d in E})
    return side, n


def complete(B):
    return len(B) >= 24 and B[0][0] == "09:15" and B[1][0] == "09:30"


def trim(DAYS, today):
    """Drop the days older than 5 years (in place)."""
    cut = (datetime.fromisoformat(str(today)[:10]).date() - timedelta(days=KEEP_DAYS)).isoformat()
    for d in [d for d in DAYS if d < cut]:
        del DAYS[d]
    return DAYS


def load(path):
    try:
        D = json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for d, r in D.items():                        # also reads the older {"o":..} form
        out[d] = r if isinstance(r, list) else [r["o"], r["orh"], r["orl"], r["c45"], r["dh"], r["dl"], r["c"], r["first"], r["pc"]]
    return out


def save(DAYS, path):
    """One line per day: small, and GitHub stores only the changed lines' worth each day."""
    lines = [f'"{d}":{json.dumps(DAYS[d], separators=(",", ":"))}' for d in sorted(DAYS)]
    with open(path, "w", encoding="utf-8") as f:
        f.write("{\n" + ",\n".join(lines) + "\n}\n")


def tables(DAYS):
    rows = []
    for d in sorted(DAYS):
        r = DAYS[d]
        pc = r[PC]
        rows.append({"orp": 100 * (r[ORH] - r[ORL]) / r[O], "rng": 100 * (r[DH] - r[DL]) / pc,
                     "ext": 100 * (max(r[DH] - r[ORH], 0) + max(r[ORL] - r[DL], 0)) / pc,
                     "up": 100 * max(r[DH] - r[ORH], 0) / pc, "dn": 100 * max(r[ORL] - r[DL], 0) / pc,
                     "p100": max(r[DH] - r[ORH], r[ORL] - r[DL]) >= 100,
                     "pos": pos(r[C45], r[ORH], r[ORL]), "first": r[FIRST], "co": r[C] > r[O]})
    med = lambda a, k: round(sorted(x[k] for x in a)[len(a) // 2], 3)
    size, side = [], []
    for b in range(3):
        a = [x for x in rows if band(x["orp"]) == b]
        size.append([b, len(a), round(100 * sum(x["rng"] >= BIG for x in a) / len(a)), med(a, "rng"), med(a, "ext"),
                     round(100 * sum(x["p100"] for x in a) / len(a))] if a else [b, 0, None, None, None, None])
    for q in range(3):
        a = [x for x in rows if x["pos"] == q]
        pc_ = lambda f: round(100 * sum(1 for x in a if f(x)) / len(a))
        side.append([q, len(a), pc_(lambda x: x["first"] == "up"), pc_(lambda x: x["first"] == "dn"), pc_(lambda x: x["co"]),
                     med(a, "up"), med(a, "dn")] if a else [q, 0, None, None, None, None, None])
    return size, side, len(rows)


def add_days(DAYS, C15, prevc, today, after_close):
    """Add every finished, complete day of C15 {date: [(hh:mm, o, h, l, c)]} that has a previous close."""
    n = 0
    for d, B in C15.items():
        if (d < today or (d == today and after_close)) and complete(B) and d in prevc:
            DAYS[d] = day_row(B, prevc[d])
            n += 1
    return n


def update(C15, DC, DAYS, now):
    """GitHub: C15 = {date: [(hh:mm, o, h, l, c)]}, DC = {date: daily close}, DAYS = kept days
    -> (DAYS with the finished days added and the last 5 years kept, the app's or30.json)."""
    today, hm = now.date().isoformat(), now.strftime("%H:%M")
    dates = sorted(DC)
    prevc = {dates[i]: DC[dates[i - 1]] for i in range(1, len(dates))}
    add_days(DAYS, C15, prevc, today, hm >= "15:45")
    trim(DAYS, today)
    size, side, n = tables(DAYS)
    pc_today = DC[max(x for x in dates if x < today)] if any(x < today for x in dates) else None
    side_exp, n_exp = expiry_tables(DAYS)
    out = {"cuts": CUTS, "big": BIG, "size": size, "side": side, "days": n, "side_exp": side_exp, "exp_days": n_exp,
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
    DAYS = load(DAYS_FILE)
    try:
        C15, DC = fetch()
        if now.strftime("%H:%M") < "15:45":
            DC.pop(now.date().isoformat(), None)      # today's daily close is not final yet
        DAYS, out = update(C15, DC, DAYS, now)
    except Exception as e:
        print(f"OR30 not updated: {e}", file=sys.stderr)
        sys.exit(0)
    save(DAYS, DAYS_FILE)
    try:                                              # today's numbers sent by the desk at 09:45 (Zerodha) are kept (9-Dec-2026)
        old = json.load(open(OUT_FILE, encoding="utf-8")).get("today") or {}
        if old.get("src") == "desk" and old.get("date") == now.date().isoformat():
            out["today"] = old
    except Exception:
        pass
    out["made"] = now.strftime("%Y-%m-%d %H:%M")
    json.dump(out, open(OUT_FILE, "w", encoding="utf-8"), separators=(",", ":"))
    print("or30.json:", out["days"], "days", out["from"], "->", out["to"], "today:", out["today"])
