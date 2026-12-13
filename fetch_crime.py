#!/usr/bin/env python3
"""Yearly town crime rates for the rentals map, from the FBI Crime Data Explorer (CDE).

Source: FBI CDE API, https://api.usa.gov/crime/fbi/cde (free api.data.gov key).
Key: env FBI_API_KEY. The machine that runs this must reach api.usa.gov.
For each town in config "towns": finds the city police department's ORI in the CA agency list
(or uses the town's "ori" in config if set), sums that department's reported violent and property
offenses for the latest full year that has data, and divides by the population the FBI reports
for it, giving crimes per 1,000 residents. Town averages only, not a safety score.
Runs only when crime.json is missing or older than crime_max_age_days (default 120), so it costs
nothing most days. Writes crime.json: {"year", "fetched", "towns": {zip: {...}}}.
Exit 0 ok or nothing due, 2 no key, 1 API error (crime.json left unchanged).
Usage: python3 fetch_crime.py [folder]
"""
import json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

API = "https://api.usa.gov/crime/fbi/cde"


def get(key, path, params=None):
    q = dict(params or {}, API_KEY=key)
    req = urllib.request.Request(f"{API}{path}?{urllib.parse.urlencode(q)}", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


LOG = [None]


def say(msg):
    line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} crime: {msg}"
    print(line)
    if LOG[0]:
        with open(LOG[0], "a") as f:
            f.write(line + "\n")


def norm(s):
    return re.sub(r"[^a-z ]", "", (s or "").lower()).strip()


def find_ori(agencies, town):
    """agencies: CDE byStateAbbr response (dict of county -> list, or a list)."""
    rows = [a for v in agencies.values() for a in (v if isinstance(v, list) else [])] if isinstance(agencies, dict) else agencies
    t = norm(town)
    best = None
    for a in rows:
        name, typ = norm(a.get("agency_name")), norm(a.get("agency_type_name"))
        if not a.get("ori"):
            continue
        if name in (t, f"{t} police department") and (typ in ("city", "") or "police" in name):
            if best is None or ("police" in name and typ == "city"):
                best = a
    return best


def year_total(resp, agency_hint):
    """Sum the agency's monthly offense counts; returns (count, population, months)."""
    off = (resp or {}).get("offenses") or {}
    act = off.get("actuals") or {}
    pick = None
    for k, series in act.items():
        lk = k.lower()
        if "clearance" in lk or lk.startswith("united states") or lk.startswith("california"):
            continue
        if not isinstance(series, dict):
            continue
        if pick is None or (agency_hint and agency_hint.lower() in lk):
            pick = series
    vals = [v for v in (pick or {}).values() if isinstance(v, (int, float))]
    if not vals:  # no counts: fall back to monthly rates per 100,000 (sum = yearly rate)
        for k, series in (off.get("rates") or {}).items():
            lk = k.lower()
            if isinstance(series, dict) and "clearance" not in lk and not lk.startswith(("united states", "california")):
                rv = [v for v in series.values() if isinstance(v, (int, float))]
                if rv:
                    return None, None, len(rv), sum(rv) / 100.0
    
    pops = (resp or {}).get("populations") or {}
    popser = None
    for k, series in (pops.get("population") or {}).items():
        if isinstance(series, dict) and not k.lower().startswith(("united states", "california")):
            popser = series
            break
    pvals = [v for v in (popser or {}).values() if isinstance(v, (int, float)) and v > 0]
    return (sum(vals) if vals else None), (max(pvals) if pvals else None), len(vals), None


def main(now=None):
    folder = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(__file__))
    cfg = json.load(open(os.path.join(folder, "config.json")))
    out = os.path.join(folder, "crime.json")
    LOG[0] = os.path.join(folder, "refresh_log.txt")
    now = now or datetime.now(timezone.utc)
    try:
        old = json.load(open(out))
    except Exception:
        old = None
    max_age = timedelta(days=int(cfg.get("crime_max_age_days", 120)))
    if old and old.get("fetched") and now - datetime.fromisoformat(old["fetched"]) < max_age and old.get("towns"):
        say("rates are recent; nothing to do.")
        return 0
    key = os.environ.get("FBI_API_KEY", "").strip()
    if not key:
        say("no FBI key: set FBI_API_KEY. Not fetched.")
        return 2
    try:
        agencies = get(key, "/agency/byStateAbbr/CA")
        result, used_year = {}, None
        for year in (now.year - 1, now.year - 2):
            result = {}
            for t in cfg.get("towns", []):
                a = {"ori": t["ori"], "agency_name": t["name"]} if t.get("ori") else find_ori(agencies, t["name"])
                if not a:
                    say(f"no police department found for {t['name']}; skipped.")
                    continue
                rec = {"name": t["name"], "ori": a["ori"], "agency": a.get("agency_name")}
                for codes, label in ((("V", "violent-crime"), "violent"), (("P", "property-crime"), "property")):
                    n = pop = None; months = 0; last_err = None
                    for code in codes:
                        try:
                            resp = get(key, f"/summarized/agency/{a['ori']}/{code}", {"from": f"01-{year}", "to": f"12-{year}"})
                        except Exception as e:
                            last_err = e
                            continue
                        n, pop, months, rate = year_total(resp, a.get("agency_name"))
                        if rate is not None and months == 12:
                            rec[label + "Per1000Direct"] = round(rate, 1)
                        if n is not None or rate is not None:
                            break
                    if n is None and last_err is not None:
                        raise last_err
                    rec[label] = n; rec["population"] = rec.get("population") or pop; rec[label + "Months"] = months
                pop = rec.get("population")
                for label in ("violent", "property"):
                    if rec.get(label) is not None and pop and rec.get(label + "Months") == 12:
                        rec[label + "Per1000"] = round(rec[label] / pop * 1000, 1)
                    elif rec.get(label + "Per1000Direct") is not None:
                        rec[label + "Per1000"] = rec.pop(label + "Per1000Direct")
                result[t["zip"]] = rec
            if sum(1 for r in result.values() if r.get("violentPer1000") is not None) >= len(cfg.get("towns", [])) // 2:
                used_year = year
                break
    except Exception as e:
        say(f"FBI API error: {e}. crime.json unchanged.")
        return 1
    if used_year is None:
        say("not enough full-year data from the FBI yet; crime.json unchanged.")
        return 0
    json.dump({"year": used_year, "fetched": now.isoformat(timespec="seconds"), "source": "FBI Crime Data Explorer",
               "towns": result}, open(out, "w"), separators=(",", ":"))
    got = sum(1 for r in result.values() if r.get("violentPer1000") is not None)
    say(f"OK: {used_year} crime rates for {got} of {len(cfg.get('towns', []))} towns.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
