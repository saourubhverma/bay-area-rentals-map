#!/usr/bin/env python3
"""Daily refresh for the parents' Bay Area rentals map.

Source: RentCast API (https://developers.rentcast.io)
  - listings: GET /v1/listings/rental/long-term (up to 500 per request)
  - typical rent: GET /v1/markets?zipCode=...&dataType=Rental (one ZIP per request)
Key: env RENTCAST_API_KEY, or the file named in config "key_file".

Budget: monthly_request_budget per RentCast billing period, which starts on billing_day (13th).
Full sweeps: on each config "sweep_days" day of the month (14th and 28th, both inside one period), one sweep pulls every page of active listings for all
config "regions" (500 per request, at most max_pages_per_area pages per area). When a sweep finishes,
its listings replace the map's listings, so delisted places drop off. A sweep that runs out of billing-period
budget, or hits an API error, saves its place (sweep.json + sweep_partial.json) and resumes on the next run;
the map keeps the previous sweep's listings until then.
Typical rent: one stale town per run, only if the budget left after reserving this period's
remaining sweeps allows it.
Hard cap: never more than monthly_request_budget requests per calendar month (counted in usage.json).
Exit 0 ok, 2 no key, 1 API error on a listing call (data left unchanged, sweep resumes next run).
Usage: python3 refresh.py [folder]
"""
import calendar, json, math, os, sys, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

API = "https://api.rentcast.io/v1"
KEEP = ["id", "formattedAddress", "addressLine1", "addressLine2", "city", "state", "zipCode", "county",
        "latitude", "longitude", "propertyType", "bedrooms", "bathrooms", "squareFootage", "lotSize",
        "yearBuilt", "hoa", "status", "price", "listingType", "listedDate", "lastSeenDate", "daysOnMarket",
        "mlsName", "mlsNumber", "listingAgent", "listingOffice", "history"]
MKT = ["averageRent", "medianRent", "minRent", "maxRent", "medianRentPerSquareFoot", "medianSquareFootage",
       "medianDaysOnMarket", "newListings", "totalListings", "lastUpdatedDate"]


def log(folder, msg):
    line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}"
    print(line)
    with open(os.path.join(folder, "refresh_log.txt"), "a") as f:
        f.write(line + "\n")


def get(key, path, params):
    url = f"{API}{path}?" + urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    req = urllib.request.Request(url, headers={"X-Api-Key": key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        total = r.headers.get("X-Total-Count")
        return json.load(r), (int(total) if total and total.isdigit() else None)


def load(path, default):
    try:
        return json.load(open(path))
    except Exception:
        return default


def save(path, data):
    tmp = path + ".tmp"
    json.dump(data, open(tmp, "w"), separators=(",", ":"))
    os.replace(tmp, path)


def slot_days(cfg):
    return sorted({max(1, min(28, int(d))) for d in cfg.get("sweep_days", [1, 16])})

def last_slot(cfg, now):
    """Most recent scheduled sweep time (06:00 UTC on a sweep day) at or before now."""
    days = slot_days(cfg)
    y, m = now.year, now.month
    for _ in range(3):
        for d in reversed(days):
            t = datetime(y, m, d, 6, tzinfo=timezone.utc)
            if t <= now:
                return t
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return None

def next_slot(cfg, after):
    """First scheduled sweep time strictly after `after`."""
    days = slot_days(cfg)
    y, m = after.year, after.month
    while True:
        for d in days:
            t = datetime(y, m, d, 6, tzinfo=timezone.utc)
            if t > after:
                return t
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)

def billing_period(cfg, now):
    """RentCast counts requests per billing period that starts on billing_day (the sign-up day), not per calendar month."""
    day = max(1, min(28, int(cfg.get("billing_day", 1))))
    y, m = now.year, now.month
    if now.day < day:
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    start = datetime(y, m, day, tzinfo=timezone.utc)
    ny, nm = (y, m + 1) if m < 12 else (y + 1, 1)
    return start, datetime(ny, nm, day, tzinfo=timezone.utc)

def main(now=None):
    folder = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(__file__))
    cfg = json.load(open(os.path.join(folder, "config.json")))
    out_path, usage_path = os.path.join(folder, "listings.json"), os.path.join(folder, "usage.json")
    data = load(out_path, {"listings": [], "towns": [], "meta": {}})
    data.setdefault("towns", []); data.setdefault("meta", {})
    now = now or datetime.now(timezone.utc)
    p_start, p_end = billing_period(cfg, now)
    period = p_start.date().isoformat()
    usage = load(usage_path, {})
    if usage.get("period") is None and usage.get("month") == p_start.strftime("%Y-%m"):
        usage["period"] = period   # older file counted by calendar month; this month began inside the current period
    if usage.get("period") != period:
        usage = {"period": period, "requests": 0}
    usage.pop("month", None)
    budget = int(cfg.get("monthly_request_budget", 48))

    key = os.environ.get("RENTCAST_API_KEY", "").strip()
    if not key and cfg.get("key_file") and os.path.exists(os.path.join(folder, cfg["key_file"])):
        key = open(os.path.join(folder, cfg["key_file"])).read().strip()
    if not key:
        log(folder, "No RentCast key: set RENTCAST_API_KEY. Nothing fetched.")
        data["meta"]["status"] = "needs_key"
        save(out_path, data)
        return 2

    # 1. full sweep of every area, resumable
    regions = cfg["regions"]
    max_pages = int(cfg.get("max_pages_per_area", 4))
    state_path, part_path = os.path.join(folder, "sweep.json"), os.path.join(folder, "sweep_partial.json")
    state = load(state_path, {})
    sweep, last = state.get("sweep"), state.get("last_sweep")
    est = int((last or {}).get("requests") or cfg.get("sweep_cost_estimate", 16))
    slot = last_slot(cfg, now)
    # only a sweep day inside the current billing period counts, so a missed day never spills into the next period
    due = last is None or (slot is not None and slot >= p_start and datetime.fromisoformat(last["started"]) < slot)
    waiting = False
    if sweep is None and due and budget - usage["requests"] < est:
        waiting = True
        log(folder, f"Sweep due but only {budget - usage['requests']} requests left this billing period (a sweep takes about {est}); waiting for the period that starts {p_end.date().isoformat()}.")
    elif sweep is None and due:
        sweep = {"started": now.isoformat(timespec="seconds"), "region_i": 0, "offset": 0, "pages_in_area": 0,
                 "requests": 0, "totals": {}, "capped": []}
        save(part_path, {})
        log(folder, "Starting a full sweep of all areas.")
    by_id = {l["id"]: l for l in data.get("listings", [])}
    today = now.date().isoformat()
    calls, finished, api_error = 0, False, None
    if sweep is not None:
        partial = load(part_path, {})
        while sweep["region_i"] < len(regions):
            if usage["requests"] >= budget:
                log(folder, "Billing-period request budget used up; the sweep resumes next period.")
                break
            region = regions[sweep["region_i"]]
            params = {"latitude": region["latitude"], "longitude": region["longitude"],
                      "radius": region["radius_miles"], "status": "Active", "limit": 500,
                      "includeTotalCount": "true", "offset": sweep["offset"]}
            params.update({k: v for k, v in cfg.get("filters", {}).items() if v})
            try:
                rows, total = get(key, "/listings/rental/long-term", params)
            except Exception as e:
                api_error = f"{region['name']} page {sweep['pages_in_area'] + 1}: {e}"
                break
            calls += 1; usage["requests"] += 1; sweep["requests"] += 1; sweep["pages_in_area"] += 1
            if total is not None:
                sweep["totals"][region["name"]] = total
            for r in rows or []:
                if r.get("latitude") is None or r.get("longitude") is None or r.get("id") in partial:
                    continue
                rec = {k: r.get(k) for k in KEEP if r.get(k) is not None}
                rec["region"] = region["name"]
                partial[r["id"]] = rec
            more = len(rows or []) >= 500 and (total is None or sweep["offset"] + 500 < total)
            if more and sweep["pages_in_area"] >= max_pages:
                sweep["capped"].append(region["name"]); more = False
            if more:
                sweep["offset"] += 500
            else:
                sweep["region_i"] += 1; sweep["offset"] = 0; sweep["pages_in_area"] = 0
        if sweep["region_i"] >= len(regions):
            finished = True
            for i, rec in partial.items():
                rec["firstSeenByUs"] = by_id.get(i, {}).get("firstSeenByUs", today)
            by_id = partial
            last = {"started": sweep["started"], "finished": now.isoformat(timespec="seconds"),
                    "requests": sweep["requests"], "listings": len(partial), "totals": sweep["totals"],
                    "capped": sweep["capped"]}
            state = {"last_sweep": last}
            if os.path.exists(part_path):
                os.remove(part_path)
        else:
            state["sweep"] = sweep
            save(part_path, partial)
        save(state_path, state)
    # safety net: drop anything RentCast hasn't seen for a long time (e.g. if sweeps stall)
    cutoff = now - timedelta(days=int(cfg.get("stale_after_days", 30)))
    def fresh(l):
        try:
            return datetime.fromisoformat(l["lastSeenDate"].replace("Z", "+00:00")) >= cutoff
        except Exception:
            return False
    listings = sorted((l for l in by_id.values() if fresh(l)), key=lambda l: l.get("lastSeenDate", ""), reverse=True)
    if api_error:
        save(usage_path, usage)
        log(folder, f"Listing API error ({api_error}). Map data unchanged; the sweep resumes next run.")
        return 1

    # 2. typical rent for the stalest town, only with budget left after reserving listing calls
    towns = {t["zip"]: t for t in data["towns"]}
    # reserve what the remaining sweep work in this billing period will cost (only sweeps the period can afford start)
    reserve = max(0, est - sweep["requests"]) if (sweep is not None and not finished) else 0
    left = budget - usage["requests"] - reserve
    nxt = next_slot(cfg, now)
    while nxt < p_end:
        if left >= est:
            reserve += est; left -= est
        nxt = next_slot(cfg, nxt)
    max_age = timedelta(days=int(cfg.get("market_max_age_days", 45)))
    def age(t):
        f = towns.get(t["zip"], {}).get("fetched")
        return now - datetime.fromisoformat(f) if f else timedelta(days=9999)
    stale = sorted((t for t in cfg.get("towns", []) if age(t) > max_age), key=age, reverse=True)
    mkt_done = 0
    for t in stale[: int(cfg.get("market_calls_per_run", 1))]:
        if usage["requests"] + reserve + 1 > budget:
            break
        try:
            res, _ = get(key, "/markets", {"zipCode": t["zip"], "dataType": "Rental", "historyRange": 12})
            usage["requests"] += 1; mkt_done += 1
            usage["town_requests"] = usage.get("town_requests", 0) + 1
        except Exception as e:
            log(folder, f"Market API error for {t['name']} {t['zip']}: {e}")
            break
        rd = res.get("rentalData") or {}
        towns[t["zip"]] = {**t, **{k: rd.get(k) for k in MKT},
                           "byBedrooms": [{k: b.get(k) for k in ("bedrooms", "medianRent", "averageRent", "totalListings")}
                                          for b in rd.get("dataByBedrooms") or []],
                           "trend": {m: (h or {}).get("medianRent") for m, h in sorted((rd.get("history") or {}).items())},
                           "fetched": now.isoformat(timespec="seconds")}
    keep_zips = {t["zip"] for t in cfg.get("towns", [])}
    running = state.get("sweep")
    next_due = None
    if not running:
        next_due = next_slot(cfg, now)
        # a sweep in this billing period only happens if the period still has a whole sweep's worth of requests
        if waiting or (next_due < p_end and budget - usage["requests"] < est):
            next_due = next_slot(cfg, p_end)
    data = {"meta": {"status": "ok", "source": "RentCast", "updated": now.isoformat(timespec="seconds"),
                     "lastSweep": last, "nextSweepDue": next_due.date().isoformat() if next_due else None,
                     "sweepInProgress": {"started": running["started"], "areasDone": running["region_i"], "areas": len(regions)} if running else None,
                     "regions": [r["name"] for r in regions], "requestsThisMonth": usage["requests"], "budget": budget, "billingPeriodEnds": p_end.date().isoformat()},
            "listings": listings, "towns": [v for z, v in towns.items() if z in keep_zips]}
    save(out_path, data); save(usage_path, usage)
    sweep_msg = (f"sweep finished: {last['listings']} listings in {last['requests']} requests" + (f", capped: {', '.join(last['capped'])}" if last['capped'] else "")) if finished \
        else (f"sweep in progress: {running['region_i']}/{len(regions)} areas, {running['requests']} requests so far" if running else "no sweep due")
    log(folder, f"OK: {calls} listing request(s), {sweep_msg}; {mkt_done} town(s) refreshed; "
                f"{len(listings)} listings on the map; {usage['requests']}/{budget} requests this billing period (ends {p_end.date().isoformat()}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
