"""Twice-a-month schedule, starting from the real state after the Dec 13 2026 sweep.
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
json.dump({"month": "2026-12", "requests": 26, "town_requests": 2}, open(os.path.join(T, "usage.json"), "w"))
json.dump({"listings": [], "towns": [{**t, "fetched": started} for t in cfg["towns"][:2]], "meta": {}}, open(os.path.join(T, "listings.json"), "w"))
day = datetime(2026, 12, 14, 14, tzinfo=timezone.utc)
starts, dues = [], []
while day < datetime(2027, 4, 1, tzinfo=timezone.utc):
    NOW[0] = day
    before = json.load(open(os.path.join(T, "sweep.json")))
    assert m.main(day) == 0, day
    after = json.load(open(os.path.join(T, "sweep.json")))
    if (after.get("last_sweep") or {}).get("started") != (before.get("last_sweep") or {}).get("started"):
        starts.append(day.date().isoformat())
    if day.date().isoformat() == "2026-12-14":
        dues.append(json.load(open(os.path.join(T, "listings.json")))["meta"]["nextSweepDue"])
    day += timedelta(days=1)
months = {}
for c in calls:
    months.setdefault(c[0].strftime("%Y-%m"), []).append(c[1])
for mth, cs in sorted(months.items()):
    print(mth, "requests", len(cs) + (26 if mth == "2026-12" else 0), "listing", sum(p.startswith("/listings") for p in cs), "town", cs.count("/markets"))
    assert len(cs) + (26 if mth == "2026-12" else 0) <= 48, mth
print("sweeps", starts, "| next due shown on Dec 14:", dues)
dj = json.load(open(os.path.join(T, "listings.json")))
print("towns with rent", len(dj["towns"]), "| next due now", dj["meta"]["nextSweepDue"])
assert starts == ["2027-01-01", "2027-01-16", "2027-02-01", "2027-02-16", "2027-03-01", "2027-03-16"], starts
assert dues == ["2027-01-01"], dues
assert len(dj["towns"]) == 24
print("ok")
