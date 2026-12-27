"""Read numeric conditions for phased massing studies in local metres."""
import re


def number(x, low=0., high=1e6):
  if type(x) not in (float, int) or not low <= x <= high:
    raise ValueError(f"expected a number between {low} and {high}")
  return float(x)


def _point(pair):
  if not isinstance(pair, list) or len(pair) != 2:
    raise ValueError("expected XY coordinates in metres")
  return tuple(number(v, -1e7, 1e7) for v in pair)


def limits(text, requested):
  """Require explicit evidence for critical limits. Keep design choices separate from limits."""
  if not isinstance(text, str) or len(text) > 60000:
    raise ValueError("check the prose conditions")
  text = " ".join(text.casefold().split())
  n = r"(\d+(?:\.\d+)?)"
  patterns = {
      "road_cost": r"phase 1 roadway length \(x" + n + r"\)",
      "cable_cost": r"phase 1 medium-voltage length \(x" + n + r"\)",
      "setback_m": r"set back (?:not less than |at least )?" + n + r" m\b",
      "hazard_m": r"class h-1\s*\([^)]{1,120}\): " + n + r" m to any occupied",
      "access_m": r"occupied and hazardous-use structures: within " + n + r" m",
      "retention_pct": n + r" percent of the total impervious area",
      "coverage_pct": r"shall not exceed " + n + r" percent of the gross lot area",
      "noise_db": r"shall not exceed " + n + r" db\(a\)",
      "height_m": r"(?:structure|building) shall (?:not )?exceed " + n + r" m",
      "total_cap": r"roadway length in metres,? shall not exceed " + n,
      "phase_cap": r"phase 1 roadway length \([^)]{1,30}\) shall not exceed " + n,
      "floor_min": r"floor-to-floor height[^.;]{0,110}between " + n + r" m",
      "floor_max": r"floor-to-floor height[^.;]{0,110}between \d+(?:\.\d+)? m and " + n + r" m",
      "segment_m": r"no drawn segment may be shorter than " + n + r" m",
      "connection_m": r"utility connections shall be drawn to within " + n + r" m",
      "eye_m": r"viewer eye height " + n + r" m",
  }
  if "addendum" in text and not re.search(
      r"no structure shall exceed " + n + r" m in height above grade",text):
    raise ValueError("check the addendum height limit")
  options = {"road_width_m": 6.5, "berm_height_m": 4., "floor_height_m": 4.}
  if requested.keys() - options.keys():
    raise ValueError("unknown site parameter")
  values = {}
  for name, pattern in patterns.items():
    found = {float(x) for x in re.findall(pattern, text)}
    if name == "height_m" and found:
      result = min(found)
    elif len(found) == 1:
      result = found.pop()
    else:
      raise ValueError(f"check {name} from the project documents")
    values[name] = number(result, .01, 100 if name.endswith("_pct") else 1e6)
  values.update({k: number(requested.get(k, v), .5, 50) for k, v in options.items()})
  if not values["floor_min"] <= values["floor_height_m"] <= values["floor_max"]:
    raise ValueError("choose a floor height within the specified range")
  return values


def read(data, brief, requested):
  """Admit only the metric, rectangular, single-frontage design family."""
  schema = data["output_schema"]
  if (not isinstance(schema, dict) or not {"networks", "buildings", "graph"} <= schema.keys()
      or not {"nodes", "edges"} <= schema["graph"].keys()
      or not {"id","type","geom","width_m","phase"} <= schema["networks"][0].keys()
      or not {"u","v","type","via"} <= schema["graph"]["edges"][0].keys()):
    raise ValueError("inspect network and graph format")
  rules = limits(data["brief_document"], requested)
  if not re.search(r"medium-voltage length in metres plus three tenths of the roadway length in metres",
                   " ".join(data["brief_document"].casefold().split())):
    raise ValueError("inspect overall cost factors")
  lower = " ".join(brief.casefold().split())
  for key, pattern in (
      ("receiver_m", r"receiver height of (\d+(?:\.\d+)?) m"),
      ("insertion_db", r"provides (\d+(?:\.\d+)?) db insertion loss"),
      ("source_min", r"greater of the building height and (\d+(?:\.\d+)?) m")):
    match = re.search(pattern, lower)
    if not match:
      raise ValueError("unknown noise convention")
    rules[key] = number(float(match[1]), .01, 100)
  site = data["site"]
  parcel = [_point(p) for p in site["parcel"]]
  if len(parcel) == 5 and parcel[0] == parcel[-1]:
    parcel.pop()
  x0, y0 = map(min, zip(*parcel))
  x1, y1 = map(max, zip(*parcel))
  if (site["crs"] != "local_meters" or site["frontage_edge"] != [0]
      or parcel != [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]
      or min(x1-x0, y1-y0) < 10 or max(x1-x0, y1-y0) > 10000):
    raise ValueError("expected rectangular metric site with frontage on its lower edge")
  if len(site["exclusions"]) > 16 or len(site["receptors"]) > 12:
    raise ValueError("inspect large site manually")
  zones = []
  for record in site["exclusions"]:
    poly = [_point(p) for p in record["polygon"]]
    if not 3 <= len(poly) <= 200:
      raise ValueError("inspect exclusion polygon")
    margin = number(record["buffer_m"])
    xmin, ymin = map(min, zip(*poly))
    xmax, ymax = map(max, zip(*poly))
    zones.append((xmin-margin, ymin-margin, xmax+margin, ymax+margin))
  receptors = [_point(p["point"]) for p in site["receptors"]]
  feeds = [_point(p["point"]) for p in site["utility_entries"] if p["kind"] == "power"]
  if len(feeds) != 1 or not x0 <= feeds[0][0] <= x1 or not y0 <= feeds[0][1] <= y1:
    raise ValueError("need one power entry on or inside parcel")
  specs, counts = {}, {}
  types = {"data_hall", "substation", "generator_yard", "cooling_plant", "berm",
           "stormwater_retention"}
  if not 5 <= len(data["program"]) <= 8:
    raise ValueError("inspect program size")
  for entry in data["program"]:
    name = entry["id"]
    use = entry["type"]
    phase = entry.get("phase", 1)
    if (not isinstance(name,str) or not 1 <= len(name) <= 80 or not name.isprintable()
        or name.strip()!=name or name in specs or name in ("GRID","GATE") or use not in types):
      raise ValueError("check unique building IDs and supported uses")
    if type(phase) is not int or phase not in (1,2) or (use!="data_hall" and phase!=1):
      raise ValueError("shared facilities must be available in the first phase")
    area = number(entry.get("min_area_m2"), 1, 1e7)
    gfa = number(entry.get("min_gfa_m2", 0), 0, 1e8)
    aspect = number(entry.get("aspect_max", 6), 1, 100)
    sound = number(entry.get("sound_power_db", 0), 0, 200)
    if use in ("generator_yard","cooling_plant","data_hall") and not sound:
      raise ValueError("inspect equipment sound power")
    if use=="data_hall" and (not gfa or "aspect_max" not in entry):
      raise ValueError("inspect hall area and aspect")
    count = entry.get("count", 1)
    if type(count) is not int or not 1 <= count <= 8:
      raise ValueError("check the number of buildings")
    counts.setdefault(use, []).append((phase, count))
    specs[name] = dict(use=use, phase=phase, area=area, aspect=aspect, gfa=gfa, sound=sound)
  if set(counts) != types or any(len(group)!=1 for k,group in counts.items() if k!="data_hall"):
    raise ValueError("expected one of each shared facility")
  for group in counts.values():
    if any(n != 1 and n != sum(q<=phase for q,_ in group) for phase,n in group):
      raise ValueError("ambiguous program quantities")
  if sorted(phase for phase,n in counts["data_hall"])!=[1,2]:
    raise ValueError("expected one new hall per phase")
  weights = data["objective"]["weights"]
  return dict(bounds=(x0, y0, x1, y1), zones=zones, feed=feeds[0], specs=specs,
              receptors=receptors, limits=rules,
              weights=(number(weights["road_length"], .001), number(weights["mv_cable_length"], .001)))
