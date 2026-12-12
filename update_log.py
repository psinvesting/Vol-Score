"""Prediction log for the iPhone app (Satish, 8-Dec-2026) — run by GitHub Actions after update_vol.py and update_or30.py.

Every trading day it saves the app's own calls, then after the close what really happened, in pred_log.json
(one short line per day, the last 5 years only, older days dropped — about 300 bytes a day, ~0.4 MB for 5 years):
  vol  : from yesterday's numbers in data.json (VIX, 10-day average range, yesterday's move) and today's 09:15 open
         (Yahoo has no 09:08 pre-open price, so the gap is open vs yesterday's close) -> score, big-day chance,
         expected range;
  or30 : from today's 09:15-09:45 candles in or30.json -> UP / DOWN / WAIT, its %, upside / downside target,
         expected range; on an expiry day also the expiry-day %;
  out  : after the close, from Yahoo's daily candle (the official close) -> open, high, low, close, which side of the
         09:45 range broke first, and for each call whether it came true (Vol: range within +-25 pts; OR30: closed on
         the called side of the open, target reached).
Same rules as the desk's prediction log.

11-Dec-2026 (Satish):
  - the day's result is written from 19:00 IST (Yahoo's official close), final at once; earlier runs leave it;
  - days sent by the desk ("src": "desk" / "desk (rebuilt)", phone_log.py on the PC) are the desk's: their calls are
    never changed here, only a result the desk had not finished yet is filled;
  - trading days missing since the log began are added (OR30 call from or30_days.json; the Vol call cannot be
    rebuilt here, the desk fills it when it is on) and get their result.
"""
import json
import sys
from datetime import datetime, timedelta

from update_or30 import IST, KEEP_DAYS, band, pos, expiry_weekday, load as load_days

LOG_FILE = "pred_log.json"
RESULT_AT = "19:00"           # today's result only from 19:00 IST (11-Dec-2026)
LOG_START = "2026-12-08"
BIG = 0.9
RULE = 3      # hit rule of 10-Dec-2026 (cushion 1/8 of the range) (see rescore); days scored under an older rule are scored again


def rescore(e):
    """Same as the desk (10-Dec-2026), every day judged (BIG / NORMAL / QUIET, UP / DOWN / WAIT):
    Vol : up reached if high >= up level - 1/8 of the expected size; down if low <= down level + 1/8 of it;
    OR30: up reached if high >= upside target - 1/8 of the 09:15-09:45 range; down if low <= downside target + 1/8;
    target hit = EITHER side reached."""
    out = e.get("out")
    if not out or out.get("h") is None:
        return
    h, l = out["h"], out["l"]
    v, ov = e.get("vol"), out.get("vol")
    if v and ov:
        ul, dl, tol = v.get("up_lvl"), v.get("dn_lvl"), (v.get("exp_pts") or 0) / 8
        ov.update(tol=round(tol, 1), up_hit=(h >= ul - tol) if ul else None, dn_hit=(l <= dl + tol) if dl else None)
        ov["hit"] = None if ov["up_hit"] is None and ov["dn_hit"] is None else bool(ov["up_hit"] or ov["dn_hit"])
    w, ow = e.get("or30"), out.get("or30")
    if w and ow:
        ut, dt, tol = w.get("up_target"), w.get("dn_target"), ((w.get("orh") or 0) - (w.get("orl") or 0)) / 8
        ow.update(tol=round(tol, 1), up_hit=(h >= ut - tol) if ut else None, dn_hit=(l <= dt + tol) if dt else None)
        ow["hit"] = None if ow["up_hit"] is None and ow["dn_hit"] is None else bool(ow["up_hit"] or ow["dn_hit"])
    out["rule"] = RULE


def desk_vol(V, today):
    """today.json, sent by the desk at 09:10 (10-Dec-2026): its pre-open price and Vol levels -> the same Vol call as the desk."""
    if V.get("date") != today or V.get("src") != "desk" or not V.get("pre") or not V.get("vol"):
        return None
    v = V["vol"]
    return {"score": v.get("score"), "pc": V.get("pc"), "open": V["pre"], "gap": v.get("gap"), "p_big": v.get("p_big"),
            "exp_pts": round(v["exp_pts"], 1) if v.get("exp_pts") else None, "exp_pct": v.get("exp_pct"),
            "up_lvl": round(v["up_lvl"], 2) if v.get("up_lvl") else None, "dn_lvl": round(v["dn_lvl"], 2) if v.get("dn_lvl") else None,
            "at": V.get("at"), "is_exp": v.get("is_exp"), "gap_src": "pre-open (desk)", "src": "desk"}


def jload(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def save(L, path=LOG_FILE):
    lines = [f'"{d}":{json.dumps(L[d], separators=(",", ":"))}' for d in sorted(L)]
    with open(path, "w", encoding="utf-8") as f:
        f.write("{\n" + ",\n".join(lines) + "\n}\n")


def is_expiry(day, holidays):
    """Weekly expiry: the expiry weekday of that period, or the trading day before it when that is a holiday."""
    d = datetime.fromisoformat(day).date()
    mon = d - timedelta(days=d.weekday())
    x = mon + timedelta(days=expiry_weekday(day))
    while x >= mon and (x.weekday() > 4 or x.isoformat() in holidays):
        x -= timedelta(days=1)
    return x == d


def vol_call(D, T):
    """D = data.json (yesterday's numbers), T = or30.json["today"] (today's open) -> the Vol call."""
    pc, o = T["pc"], T["o"]
    r10 = D.get("r10pct")
    vix = D.get("vix")
    pm = abs(100 * D["chg"] / (D["close"] - D["chg"])) if D.get("chg") is not None and D.get("close") else None
    gap = abs(100 * (o - pc) / pc)
    sc = (0 if vix is None else 2 if vix >= 18.9 else 1 if vix >= 15.6 else 0) + \
         (0 if r10 is None else 2 if r10 >= 1.26 else 1 if r10 >= 1.05 else 0) + \
         (2 if gap >= 0.6 else 1 if gap >= 0.35 else 0) + (1 if pm is not None and pm >= 1 else 0)
    row = next((r for r in D.get("tab") or [] if r[0] == min(sc, 5)), None)
    if not row:
        return None
    up = row[4] / 100 * pc if len(row) > 5 and row[4] else None      # typical rise / fall from the open
    dn = row[5] / 100 * pc if len(row) > 5 and row[5] else None
    return {"score": sc, "pc": pc, "open": o, "gap": round(100 * (o - pc) / pc, 3), "p_big": row[2],
            "exp_pts": round(row[3] / 100 * pc, 1), "exp_pct": row[3],
            "up_lvl": round(o + up, 2) if up else None, "dn_lvl": round(o - dn, 2) if dn else None}


def or30_call(O, T, exp):
    q = pos(T["p945"], T["orh"], T["orl"])
    S = O["side"][q]
    orp = 100 * (T["orh"] - T["orl"]) / T["o"]
    Z = O["size"][band(orp)]
    pc = T["pc"]
    up = S[5] / 100 * pc if S[1] and S[5] is not None else 0
    dn = S[6] / 100 * pc if S[1] and S[6] is not None else 0
    rec = {"call": ["DOWN", "WAIT", "UP"][q], "open": T["o"], "orh": T["orh"], "orl": T["orl"], "p945": T["p945"], "pc": pc,
           "co": S[4], "hf": S[2], "lf": S[3], "n": S[1], "exp_pts": round(Z[3] / 100 * pc, 1) if Z[1] else None, "p_big": Z[2],
           "up_target": round(T["orh"] + up, 2) if up >= 1 else None, "dn_target": round(T["orl"] - dn, 2) if dn >= 1 else None,
           "is_exp": exp}
    if exp and O.get("side_exp"):
        E = O["side_exp"][q]
        rec["exp_co"], rec["exp_n"] = E[4], E[1]
    return rec


def outcome(e, bar, first, final):
    o, h, l, c = bar
    out = {"final": final, "o": round(o, 2), "h": round(h, 2), "l": round(l, 2), "c": round(c, 2), "first": first}
    v = e.get("vol")
    if v:
        rp = h - l
        out["vol"] = {"rng_pts": round(rp, 1), "big": 100 * rp / v["pc"] >= BIG, "err": round(rp - v["exp_pts"], 1),
                      "within25": abs(rp - v["exp_pts"]) <= 25,
                      "up_hit": (h >= v["up_lvl"]) if v.get("up_lvl") else None, "dn_hit": (l <= v["dn_lvl"]) if v.get("dn_lvl") else None}
    w = e.get("or30")
    if w:
        call = w["call"]
        out["or30"] = {"right": None if call == "WAIT" else (c > o if call == "UP" else c < o),
                       "up_hit": (h >= w["up_target"]) if w.get("up_target") else None,
                       "dn_hit": (l <= w["dn_target"]) if w.get("dn_target") else None,
                       "first_right": None if call == "WAIT" or not first else first == ("up" if call == "UP" else "dn"),
                       "rng_pts": round(h - l, 1), "size_hit": (h - l) >= w["exp_pts"] if w.get("exp_pts") else None}
    rescore(dict(e, out=out))
    return out


def daily_bars():
    import yfinance as yf
    df = yf.Ticker("^NSEI").history(period="1mo", interval="1d", auto_adjust=False)
    return {ts.date().isoformat(): (float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"]))
            for ts, r in df.iterrows() if r["Close"] == r["Close"] and r["High"] > 0}


def main():
    now = datetime.now(IST)
    today, hm = now.date().isoformat(), now.strftime("%H:%M")
    L = jload(LOG_FILE, {})
    L.pop("_made", None)                                    # when the log was last written (IST), for the app (12-Dec-2026)
    D, O = jload("data.json", {}), jload("or30.json", {})
    hol = set(jload("holidays.json", {}).get("days") or [])
    T = O.get("today") or {}
    # ---- the desk's 09:10 Vol call (pre-open + levels), so the app logs the same levels as the desk
    desk = lambda d: str((L.get(d) or {}).get("src", "")).startswith("desk")
    dv = desk_vol(jload("today.json", {}), today) if now.weekday() < 5 else None
    if dv and hm >= "09:10" and not desk(today) and (L.get(today, {}).get("vol") or {}).get("src") != "desk":
        L.setdefault(today, {})["vol"] = dv
    # ---- today's calls (morning runs, once 09:45 has passed)
    if now.weekday() < 5 and T.get("date") == today and hm >= "09:45" and not desk(today):
        e = L.setdefault(today, {})
        exp = is_expiry(today, hol)
        if "or30" not in e:
            e["or30"] = dict(or30_call(O, T, exp), at=hm)
        if "vol" not in e and D.get("asof", "") < today and D.get("tab"):
            v = vol_call(D, T)
            if v:
                e["vol"] = dict(v, at=hm, is_exp=exp, gap_src="09:15 open")
        elif "vol" in e and e["vol"].get("up_lvl") is None and D.get("asof", "") < today and D.get("tab"):
            v = vol_call(D, T)                                # a call saved before the levels were added (8-Dec-2026)
            if v and v.get("score") == e["vol"].get("score"):
                e["vol"].update(up_lvl=v.get("up_lvl"), dn_lvl=v.get("dn_lvl"))
    # ---- trading days missing since the log began (PC off and no run that day): the OR30 call from or30_days.json
    days = load_days("or30_days.json")
    side = O.get("side") and O.get("size")
    d = datetime.fromisoformat(min([LOG_START] + list(L))).date()
    while d.isoformat() < today:
        k = d.isoformat()
        if d.weekday() < 5 and k not in hol and k not in L and k in days and side:
            r = days[k]                                     # [o, orh, orl, c45, dh, dl, c, first, pc]
            try:
                L[k] = {"src": "yahoo (filled)", "or30": dict(or30_call(O, {"o": r[0], "orh": r[1], "orl": r[2], "p945": r[3], "pc": r[8]},
                                                                       is_expiry(k, hol)), at="filled")}
            except Exception as ex:
                print("could not fill", k, ex, file=sys.stderr)
        d += timedelta(days=1)
    # ---- outcomes: past days at any run, today from 19:00 IST (final at once); a desk day only if the desk had not finished it
    todo = [d for d, e in L.items() if not (e.get("out") or {}).get("final") and (d < today or hm >= RESULT_AT)]
    if todo:
        try:
            bars = daily_bars()
        except Exception as ex:
            print("no daily candles:", ex, file=sys.stderr)
            bars = {}
        for d in todo:
            if d in bars:
                k = days.get(d)
                L[d]["out"] = outcome(L[d], bars[d], k[7] if k else None, True)
    for d, e in L.items():                                  # every day under the current hit rule
        if e.get("out") and e["out"].get("rule") != RULE:
            rescore(e)
    cut = (now.date() - timedelta(days=KEEP_DAYS)).isoformat()
    L = {d: v for d, v in L.items() if d >= cut}            # the last 5 years only
    L["_made"] = now.strftime("%Y-%m-%d %H:%M")
    save(L)
    print("pred_log.json:", len(L) - 1, "days", ", ".join(f"{d}:{sorted(L[d])}" for d in sorted(L)[-4:-1]))


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        print("log not updated:", ex, file=sys.stderr)
