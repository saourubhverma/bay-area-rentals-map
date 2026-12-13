import importlib.util, json, os, shutil, sys, tempfile
from datetime import datetime, timezone
HERE = sys.argv[1]
spec = importlib.util.spec_from_file_location("fc", os.path.join(HERE, "fetch_crime.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
cfg = json.load(open(os.path.join(HERE, "config.json")))
agencies = {"San Francisco": [{"ori": "CA0380100", "agency_name": "San Francisco Police Department", "agency_type_name": "City"},
                              {"ori": "CA0380000", "agency_name": "San Francisco County Sheriff", "agency_type_name": "County"}]}
for i, t in enumerate(cfg["towns"]):
    if t["name"] != "San Francisco":
        agencies.setdefault("X", []).append({"ori": f"CA{i:07d}", "agency_name": f"{t['name']} Police Department", "agency_type_name": "City"})
calls = []
def fake(key, path, params=None):
    calls.append(path)
    if path.startswith("/agency"): return agencies
    year = params["from"][-4:]
    if year == "2026": return {"offenses": {"actuals": {}}}
    code = path.rsplit("/", 1)[1]
    if code in ("violent-crime", "property-crime"): raise RuntimeError("should not be needed")
    per = 50 if code == "V" else 300
    months = {f"{mm:02d}-{year}": per for mm in range(1, 13)}
    return {"offenses": {"actuals": {"Agency Offenses": months, "Agency Clearances": {k: 1 for k in months},
                                      "United States Offenses": {k: 9e5 for k in months}}},
            "populations": {"population": {"Agency": {k: 100000 for k in months}, "California": {k: 3.9e7 for k in months}}}}
m.get = fake
T = tempfile.mkdtemp(); shutil.copy(os.path.join(HERE, "config.json"), T); sys.argv = ["x", T]
os.environ.pop("FBI_API_KEY", None)
assert m.main(datetime(2027, 1, 5, tzinfo=timezone.utc)) == 2
os.environ["FBI_API_KEY"] = "k"
assert m.main(datetime(2027, 1, 5, tzinfo=timezone.utc)) == 0
d = json.load(open(os.path.join(T, "crime.json")))
sf = d["towns"]["94110"]
print(d["year"], len(d["towns"]), sf)
assert d["year"] == 2025 and sf["ori"] == "CA0380100" and sf["violentPer1000"] == 6.0 and sf["propertyPer1000"] == 36.0
n = len(calls); assert m.main(datetime(2027, 2, 5, tzinfo=timezone.utc)) == 0 and len(calls) == n  # not due
print("calls first run", n, "ok")
