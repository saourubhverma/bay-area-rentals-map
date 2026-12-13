import importlib.util, json, os, shutil, sys, tempfile
from datetime import datetime, timezone, timedelta
HERE = sys.argv[1]
spec = importlib.util.spec_from_file_location("refresh", os.path.join(HERE, "refresh.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
cfg = json.load(open(os.path.join(HERE, "config.json")))
# fake source: per area count; Central Valley huge to test cap
COUNTS = {r["name"]: n for r, n in zip(cfg["regions"], [1647, 1200, 900, 700, 800, 3000, 400])}
calls = []; NOW = [None]; FAIL = [None]
def fake(key, path, params):
    calls.append((NOW[0], path, params.get("offset")))
    if FAIL[0] and len(calls) == FAIL[0]:
        raise RuntimeError("boom")
    if path == "/markets":
        return {"rentalData": {"medianRent": 2500, "history": {"2026-11": {"medianRent": 2450}}}}, None
    name = next(r["name"] for r in cfg["regions"] if (r["latitude"], r["longitude"]) == (params["latitude"], params["longitude"]))
    n = COUNTS[name]; off = params["offset"]
    ts = NOW[0].isoformat().replace("+00:00", "Z")
    rows = [{"id": f"{name}-{i}-{NOW[0].month}", "latitude": 37.5, "longitude": -122, "price": 2000, "lastSeenDate": ts}
            for i in range(off, min(off + 500, n))]
    return rows, n
m.get = fake
os.environ["RENTCAST_API_KEY"] = "test"
T = tempfile.mkdtemp(); shutil.copy(os.path.join(HERE, "config.json"), T); sys.argv = ["x", T]
start = datetime(2026, 12, 14, 14, tzinfo=timezone.utc)
FAIL[0] = 5   # an API error mid-sweep on the 5th request
log = []
for d in range(60):
    NOW[0] = start + timedelta(days=d)
    rc = m.main(NOW[0])
    if d == 0: assert rc == 1, rc; FAIL[0] = None
    else: assert rc == 0, (d, rc)
    u = json.load(open(os.path.join(T, "usage.json"))); dj = m.load(os.path.join(T, "listings.json"), {"listings": [], "meta": {}})
    log.append((NOW[0].date().isoformat(), u["requests"], len(dj["listings"]), (dj["meta"].get("lastSweep") or {}).get("finished", "")[:10]))
by_month = {}
for c in calls:
    if c[0] and not (FAIL[0] is None and False):
        by_month.setdefault(c[0].strftime("%Y-%m"), []).append(c)
for mth, cs in sorted(by_month.items()):
    print(mth, "requests", len(cs), "listing", sum(1 for c in cs if c[1].startswith("/listings")), "market", sum(1 for c in cs if c[1] == "/markets"))
    assert len(cs) <= 48 + (1 if mth == "2026-12" else 0), "over budget"  # +1: the failed call isn't counted
for row in log[:3] + log[9:12] + log[-3:]: print(row)
st = json.load(open(os.path.join(T, "sweep.json"))); print("last sweep", st["last_sweep"]["requests"], st["last_sweep"]["listings"], st["last_sweep"]["capped"])
dj = json.load(open(os.path.join(T, "listings.json"))); print("meta", {k: dj["meta"][k] for k in ("nextSweepDue", "sweepInProgress", "requestsThisMonth")}, "towns", len(dj["towns"]))
assert st["last_sweep"]["capped"] == ["Central Valley (Tracy to Modesto)"] or "Central Valley" in st["last_sweep"]["capped"][0]
assert not os.path.exists(os.path.join(T, "sweep_partial.json")) or "sweep" in st
print("ok")
