"""Twice-a-month schedule per RentCast billing period (13th to 13th), starting from the real state on Dec 22 2026.
Fake RentCast with the real per-area counts (23 requests a sweep). Run: python3 tests/test_schedule.py <site folder>"""
import importlib.util, json, os, shutil, sys, tempfile
from datetime import datetime, timezone, timedelta
HERE = sys.argv[1]
spec = importlib.util.spec_from_file_location("refresh", os.path.join(HERE, "refresh.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
cfg = json.load(open(os.path.join(HERE, "config.json")))
COUNTS = dict(zip([r["name"] for r in cfg["regions"]], [1647, 2268, 1317, 1050, 3417, 1100, 617]))
calls = []; NOW = [None]
def fake(key, path, params):
    calls.append((NOW[0], path))
    if path == "/markets":
        return {"rentalData": {"medianRent": 2500}}, None
    name = next(r["name"] for r in cfg["regions"] if (r["latitude"], r["longitude"]) == (params["latitude"], params["longitude"]))
    n, off = COUNTS[name], params["offset"]
    ts = NOW[0].isoformat().replace("+00:00", "Z")
    return [{"id": f"{name}-{i}", "latitude": 37.5, "longitude": -122, "price": 2000, "lastSeenDate": ts} for i in range(off, min(off + 500, n))], n
m.get = fake
os.environ["RENTCAST_API_KEY"] = "test"
T = tempfile.mkdtemp(); shutil.copy(os.path.join(HERE, "config.json"), T); sys.argv = ["x", T]
started = "2026-12-13T23:57:23+00:00"
json.dump({"last_sweep": {"started": started, "finished": started, "requests": 23, "listings": 8818, "totals": {}, "capped": []}}, open(os.path.join(T, "sweep.json"), "w"))
USED = 44   # real count in usage.json on Dec 22 (old calendar-month format)
json.dump({"month": "2026-12", "requests": USED, "town_requests": 19}, open(os.path.join(T, "usage.json"), "w"))
json.dump({"listings": [], "towns": [{**t, "fetched": started} for t in cfg["towns"][:20]], "meta": {}}, open(os.path.join(T, "listings.json"), "w"))
day = datetime(2026, 12, 22, 18, tzinfo=timezone.utc)
starts, dues = [], []
while day < datetime(2027, 4, 12, tzinfo=timezone.utc):
    NOW[0] = day
    before = json.load(open(os.path.join(T, "sweep.json")))
    assert m.main(day) == 0, day
    after = json.load(open(os.path.join(T, "sweep.json")))
    if (after.get("last_sweep") or {}).get("started") != (before.get("last_sweep") or {}).get("started"):
        starts.append(day.date().isoformat())
    if day.date().isoformat() == "2026-12-22":
        dues.append(json.load(open(os.path.join(T, "listings.json")))["meta"]["nextSweepDue"])
    day += timedelta(days=1)
periods = {}
for c in calls:
    periods.setdefault(m.billing_period(cfg, c[0])[0].date().isoformat(), []).append(c[1])
for per, cs in sorted(periods.items()):
    n = len(cs) + (USED if per == "2026-12-13" else 0)
    print("period from", per, "requests", n, "listing", sum(p.startswith("/listings") for p in cs), "town", cs.count("/markets"))
    assert n <= 48, per
print("sweeps", starts, "| next due shown on Dec 14:", dues)
dj = json.load(open(os.path.join(T, "listings.json")))
print("towns with rent", len(dj["towns"]), "| next due now", dj["meta"]["nextSweepDue"])
assert starts == ["2027-01-14", "2027-01-28", "2027-02-14", "2027-02-28", "2027-03-14", "2027-03-28"], starts
assert dues == ["2027-01-14"], dues
assert len(dj["towns"]) == 24
print("ok")
