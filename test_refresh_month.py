import importlib.util, json, os, shutil, sys, tempfile
from datetime import datetime, timezone, timedelta
spec = importlib.util.spec_from_file_location("refresh", os.path.join(os.path.dirname(os.path.abspath(__file__)), "refresh.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
calls = []
NOW = [None]
def fake(key, path, params):
    calls.append((NOW[0].date(), path, params))
    if path == "/markets":
        return {"rentalData": {"medianRent": 2500, "averageRent": 2600, "totalListings": 40,
                "dataByBedrooms": [{"bedrooms": 1, "medianRent": 2200}], "history": {"2026-11": {"medianRent": 2450}}}}, None
    ts = NOW[0].isoformat().replace("+00:00", "Z")
    return [{"id": f"{params['latitude']},{params['longitude']}-{i}", "latitude": params["latitude"], "longitude": params["longitude"],
             "price": 2000 + i, "lastSeenDate": ts} for i in range(5)], 900
m.get = fake
os.environ["RENTCAST_API_KEY"] = "test"
T = tempfile.mkdtemp()
shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), T)
sys.argv = ["x", T]
start = datetime(2027, 1, 1, 14, tzinfo=timezone.utc)
for d in range(31):
    NOW[0] = start + timedelta(days=d)
    assert m.main(NOW[0]) == 0
jan = [c for c in calls if c[0].month == 1]
lst = [c for c in jan if c[1].startswith("/listings")]; mk = [c for c in jan if c[1] == "/markets"]
d = json.load(open(os.path.join(T, "listings.json")))
regions = {l["region"] for l in d["listings"]}
print("Jan requests", len(jan), "listing", len(lst), "market", len(mk), "towns filled", len(d["towns"]), "regions present", len(regions), "listings", len(d["listings"]))
print("ok") if (len(jan) <= 48 and len(lst) == 31 and len(regions) == 7 and len(mk) == 17) else print("FAIL")
# <= 48 and len(lst) == 31 and len(regions) == 7 and len(mk) == 17
