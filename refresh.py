#!/usr/bin/env python3
"""Daily refresh for the parents' Bay Area rentals map.

Source: RentCast API (https://developers.rentcast.io)
  - listings: GET /v1/listings/rental/long-term (up to 500 per request)
  - typical rent: GET /v1/markets?zipCode=...&dataType=Rental (one ZIP per request)
Key: env RENTCAST_API_KEY, or the file named in config "key_file".
Network: the machine that runs this must be allowed to reach api.rentcast.io.

Each run:
  1. Picks today's region (rotates through config "regions" by date) and pulls its newest-seen listings.
  2. If the month's request budget allows (listing calls for the rest of the month are reserved first),
     refreshes typical rent for the stalest town in config "towns".
  3. Merges into listings.json (listings + towns), drops listings unseen for stale_after_days.
  4. Counts requests per month in usage.json, logs to refresh_log.txt.
Exit 0 ok, 2 no key, 1 API error on the listing call (data left unchanged).
Usage: python3 refresh.py [folder]
"""
import calendar, json, os, sys, urllib.parse, urllib.request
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


def main(now=None):
    folder = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(__file__))
    cfg = json.load(open(os.path.join(folder, "config.json")))
    out_path, usage_path = os.path.join(folder, "listings.json"), os.path.join(folder, "usage.json")
    data = load(out_path, {"listings": [], "towns": [], "meta": {}})
    data.setdefault("towns", []); data.setdefault("meta", {})
    now = now or datetime.now(timezone.utc)
    month = now.strftime("%Y-%m")
    usage = load(usage_path, {})
    if usage.get("month") != month:
        usage = {"month": month, "requests": 0}
    budget = int(cfg.get("monthly_request_budget", 48))

    key = os.environ.get("RENTCAST_API_KEY", "").strip()
    if not key and cfg.get("key_file") and os.path.exists(os.path.join(folder, cfg["key_file"])):
        key = open(os.path.join(folder, cfg["key_file"])).read().strip()
    if not key:
        log(folder, "No RentCast key: set RENTCAST_API_KEY. Nothing fetched.")
        data["meta"]["status"] = "needs_key"
        save(out_path, data)
        return 2

    # 1. today's region
    regions = cfg["regions"]
    region = regions[now.date().toordinal() % len(regions)]
    base = {"latitude": region["latitude"], "longitude": region["longitude"], "radius": region["radius_miles"],
            "status": "Active", "limit": 500, "includeTotalCount": "true"}
    base.update({k: v for k, v in cfg.get("filters", {}).items() if v})
    got, total, calls = [], None, 0
    try:
        for i in range(int(cfg.get("listing_calls_per_run", 1))):
            if usage["requests"] >= budget:
                log(folder, "Monthly request budget used up; skipping listing call.")
                break
            rows, t = get(key, "/listings/rental/long-term", dict(base, offset=i * 500))
            calls += 1; usage["requests"] += 1
            total = t if t is not None else total
            got.extend(rows)
            if len(rows) < 500:
                break
    except Exception as e:
        save(usage_path, usage)
        log(folder, f"Listing API error ({region['name']}): {e}. Data unchanged.")
        return 1

    by_id = {l["id"]: l for l in data.get("listings", [])}
    today = now.date().isoformat()
    for r in got:
        if r.get("latitude") is None or r.get("longitude") is None:
            continue
        rec = {k: r.get(k) for k in KEEP if r.get(k) is not None}
        rec["region"] = region["name"]
        rec["firstSeenByUs"] = by_id.get(r["id"], {}).get("firstSeenByUs", today)
        by_id[r["id"]] = rec
    cutoff = now - timedelta(days=int(cfg.get("stale_after_days", 9)))
    def fresh(l):
        try:
            return datetime.fromisoformat(l["lastSeenDate"].replace("Z", "+00:00")) >= cutoff
        except Exception:
            return False
    listings = sorted((l for l in by_id.values() if fresh(l)), key=lambda l: l.get("lastSeenDate", ""), reverse=True)

    # 2. typical rent for the stalest town, only with budget left after reserving listing calls
    towns = {t["zip"]: t for t in data["towns"]}
    days_left = calendar.monthrange(now.year, now.month)[1] - now.day
    reserve = days_left * int(cfg.get("listing_calls_per_run", 1))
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
    data = {"meta": {"status": "ok", "source": "RentCast", "updated": now.isoformat(timespec="seconds"),
                     "regionThisRun": region["name"], "fetchedThisRun": len(got), "matchingAtSource": total,
                     "regions": [r["name"] for r in regions], "requestsThisMonth": usage["requests"], "budget": budget},
            "listings": listings, "towns": [v for z, v in towns.items() if z in keep_zips]}
    save(out_path, data); save(usage_path, usage)
    log(folder, f"OK: {region['name']}: {len(got)} fetched of {total} at source; {mkt_done} town(s) refreshed; "
                f"{len(listings)} listings kept; {usage['requests']}/{budget} requests this month.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
