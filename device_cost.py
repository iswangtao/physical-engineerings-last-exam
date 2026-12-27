"""Select documented electrical device components and price the installed quantities."""
from collections import Counter
from decimal import Decimal, ROUND_CEILING
import re

import device_standards


def _clean(text):
  return " ".join(text.replace("*", "").replace(chr(96), "").split())


def _tables(documents):
  for path, text in sorted(documents.items()):
    header = None
    for n, raw in enumerate(text.splitlines(), 1):
      line = raw.strip()
      if not line.startswith("|"):
        header = None
        continue
      row = [_clean(t) for t in line.strip("|").split("|")]
      if header is None:
        header = [c.upper() for c in row]
      elif not all(re.fullmatch(":?-+:?", c) for c in row):
        yield path, n, header, row


def _one(values, label):
  if len(values) != 1:
    raise ValueError(f"verify {label}, found {len(values)} distinct matches")
  return next(iter(values))


def _bands(row):
  bands = []
  expected = 1
  if not row or len(row) % 2:
    raise ValueError("missing quantity/rate pair")
  for band, rate in zip(row[::2], row[1::2]):
    m = re.fullmatch(r"(\d+)\s*(?:[-–—]\s*(\d+)|\+)", band)
    if not m or int(m[1]) != expected or not re.fullmatch(r"\$?\d{1,12}(?:\.\d{1,2})?", rate):
      raise ValueError(f"check break {band!r} and rate {rate!r}")
    high = int(m[2]) if m[2] else None
    if high is not None and high < expected:
      raise ValueError("reversed quantity interval")
    bands.append((expected, high, Decimal(rate.lstrip("$")), band))
    expected = high + 1 if high is not None else None
  if expected is not None:
    raise ValueError("last price band needs an open upper bound")
  return bands


def _read(documents):
  products, rates, requirements = {}, {}, {}
  for path, n, header, row in _tables(documents):
    ref = f"{path}:{n}"
    if header[:3] == ["CONDITION", "HOW IT IS DETERMINED", "WHAT THIS SECTION REQUIRES"]:
      if len(row) != len(header) or row[0] in requirements or not row[2]:
        raise ValueError(f"{ref} check condition evidence")
      requirements[row[0]] = row[2].upper()
      continue
    if header[:2] != ["LINE ITEM", "DESCRIPTION"]:
      continue
    if len(row) != len(header) or not all(row[:2]):
      raise ValueError(f"{ref} incomplete product record")
    key, description = row[:2]
    if header[2:4] == ["UNIT", "CARTON"]:
      if (key in rates or not row[3].isdigit() or not 1 <= int(row[3]) <= 10**8
          or not all(re.fullmatch(r"BAND \d+", c) for c in header[4::2])
          or any(c != "RATE" for c in header[5::2])):
        raise ValueError(f"{ref} check duplicate, carton or band headings for {key}")
      try:
        bands = _bands(row[4:])
      except ValueError as exc:
        raise ValueError(f"{ref} {key} {exc}") from exc
      rates[key] = dict(unit=row[2], carton=int(row[3]), bands=bands, rate_source=ref)
    elif {"LISTED FOR", "CLASS", "UNIT"} <= set(header):
      if key in products:
        raise ValueError(f"{ref} duplicate catalogue item {key}")
      tags = {c.strip().upper() for c in row[header.index("LISTED FOR")].split(",")}
      products[key] = dict(unit=row[header.index("UNIT")], description=description,
                           kind=row[header.index("CLASS")].upper(), tags=tags,
                           text=description.upper(), source=ref)
  if not rates or not products or not requirements:
    raise ValueError("need the priced quantity bands, catalogue listings and condition table")
  for key, part in products.items():
    if key in rates:
      if not part["unit"] or rates[key]["unit"] != part["unit"]:
        raise ValueError(f"{key} catalogue and price list units differ")
      part.update(rates[key])
  texts = [_clean(text).upper() for text in documents.values()]
  opr = _one({t for t in texts if "OWNER'S PROJECT REQUIREMENTS" in t}, "owner's requirements")
  criteria = _one({t for t in texts if "THE PRICING METHOD" in t}, "takeoff criteria")
  if ("NEXT WHOLE CARTON" not in opr or "NEXT WHOLE CARTON" not in criteria
      or "BAND THAT ITEM'S OWN REQUIRED QUANTITY" not in criteria
      or "SUM OF THE EXTENDED PRICES OF THE ATTRIBUTION ROWS" not in criteria):
    raise ValueError("verify rounding, price basis and basket definition")
  spare = _one({Decimal(v) for v in re.findall(r"(\d+(?:\.\d+)?)\s*(?:PERCENT|%) SPARE STOCK", opr)},
               "spare percentage")
  restated = {Decimal(v) for v in re.findall(r"SPARE STOCK OF (\d+(?:\.\d+)?) PERCENT", criteria)}
  if restated != {spare} or spare > 100:
    raise ValueError("check spare stock against both the owner and the pricing method")
  sections = {}
  for t in texts:
    match = re.match(r"# SECTION (\d\d \d\d \d\d)\b", t)
    if match:
      if match[1] in sections:
        raise ValueError(f"verify governing issue of Section {match[1]}")
      sections[match[1]] = t
  return products, requirements, spare, sections, " ".join(texts)


def _numbers(description, unit):
  return {int(n) for n in re.findall(r"\b(\d+)\s*" + unit + r"\b", description)}


def _assembly(record, condition, products, rules, sections, documents, guides=None):
  """Return candidate line items per required component, with multiplicity and source clauses."""
  desc = record["description"].upper()
  mounting = record["mounting"].upper()
  branch = record["branch"].upper()
  station = "STATION" in desc and "MANUAL" in desc
  notification = "NOTIFICATION" in desc
  detector = "DETECTOR" in desc and "SMOKE" in desc
  duct = detector and "DUCT" in desc
  if (station or notification or detector) and record.get("spec") != "28 31 76":
    raise ValueError("confirm the scheduled alarm section")
  if not (station or notification or detector) and record.get("spec") != "26 20 00":
    raise ValueError("confirm the scheduled wiring-device section")
  floor = "ACCESS FLOOR" in mounting
  isolated = "ISOLATED GROUND" in desc or "ISOLATED-GROUND" in desc
  assigned = ("CEILING" if duct else "EMERGENCY" if branch == "EMERGENCY" else "IG" if isolated
              else "ACCESS-FLOOR" if floor else "CEILING" if mounting == "CEILING" else None)
  if branch not in ("EMERGENCY", "NORMAL") or (not assigned and mounting != "WALL"):
    raise ValueError("confirm schedule branch and mounting")
  if (condition not in rules or (assigned and condition != assigned)
      or (not assigned and condition not in ("DRY-STUD", "DRY-MASONRY", "RATED-2HR", "DAMP"))):
    raise ValueError(f"check location against schedule and condition table, expected {assigned or 'a wall condition'}")
  expected = {"IG": "INSULATED", "EMERGENCY": "SEPARATE", "CEILING": "MOUNTING BOX",
              "ACCESS-FLOOR": "FLOOR BOX", "RATED-2HR": "FIRESTOP PAD", "DAMP": "GFCI",
              "DRY-STUD": "PLASTER RING", "DRY-MASONRY": "NO PLASTER RING"}
  if expected[condition] not in rules[condition]:
    raise ValueError("reconcile changed condition requirements")
  parts, notes, issues, refs = [], [], [], []
  guides=guides or {}

  def clause(section, article, *words):
    text = sections.get(section, "")
    match = re.search(r"### " + re.escape(article) + r" (.*?)(?= ##|$)", text)
    if not match or not all(w in match[1] for w in words):
      raise ValueError(f"verify Section {section} §{article} for {' / '.join(words)}")
    refs.append(section + " §" + article)

  def options(kind, tags=(), words=(), test=None):
    return tuple(sorted(k for k, p in products.items() if p["kind"] == kind
        and set(tags) <= p["tags"] and all(w in p["text"] for w in words)
        and (test is None or test(p))))

  def include(label, candidates, factor=1):
    offers = tuple(k for k in candidates if "bands" in products[k])
    if not offers:
      raise ValueError(f"no priced listed {label}. Confirm product or substitution")
    parts.append((offers, factor))

  boxes, devices, alarms, fire = "26 05 33", "26 20 00", "28 31 76", "07 84 00"
  square = options("BOX", ["DRY"], ["OUTLET"], lambda p: bool(
      re.search(r"\b(?:4 IN|100 MM) SQUARE\b", p["text"])))
  rated = condition == "RATED-2HR"
  masonry = condition == "DRY-MASONRY"
  wet = condition == "DAMP" or "WEATHER-RESISTANT" in desc or "WHILE-IN-USE" in desc

  def finish():
    return parts, list(dict.fromkeys(refs)), notes, issues

  def wall(n=1):
    if masonry:
      clause(boxes, "2.3", "MASONRY BOX", "NOT USED")
      include("masonry box", options("BOX", ["MASONRY"], ["MASONRY"]), n)
    else:
      clause(boxes, "2.2", "SQUARE", "RAISED PLASTER RING")
      include("dry square outlet box", square, n)
      include("raised ring", options("RING", ["DRY"], ["PLASTER", "RAISED"]), n)

  nboxes = 1
  if duct:
    clause(alarms, "1.3", "FURNISHED UNDER DIVISION 23", "DOES NOT CARRY THE DETECTOR")
    include("duct detector installation only", options("LABOUR", ["INSTALL-ONLY", "FURNISHED-BY-DIV-23"],
                                                        ["DUCT", "DETECTOR"]))
    notes.append("Installation, wiring and interlock only. Division 23 furnishes the detector.")
    return finish()
  if detector:
    if "PHOTOELECTRIC" not in desc or condition not in ("CEILING", "ACCESS-FLOOR"):
      raise ValueError("no supported detector technology and mounting combination")
    clause(alarms, "2.3", "PHOTOELECTRIC", "BASE")
    clause(alarms, "3.2", "100 MM")
    clause(boxes, "2.9", "MOUNTING BOX")
    include("smoke detector with base", options("APPLIANCE", ["FIRE-ALARM", "DETECTOR", condition],
                                                 ["PHOTOELECTRIC", "BASE"]))
    include("detector mounting box", square)
    return finish()
  if floor and "FLOOR" in desc and "BOX" in desc:
    clause(boxes, "2.6", "RECESSED FLOOR BOX")
    gang = re.search(r"\b(\w+)-GANG\b", desc)
    include("recessed access-floor box", options("BOX", ["ACCESS-FLOOR"], ["RECESSED", "FLOOR"],
            lambda p: (not gang or gang[0] in p["text"]) and "ON GRADE" not in p["text"]))
    return finish()
  if assigned in ("CEILING", "ACCESS-FLOOR"):
    raise ValueError("inspect mounting against the scheduled device class")
  if wet and (station or notification):
    supply=guides.get("supply")
    check=(". Check the "+supply.replace(" "," V ")+" default in UFGS 28 31 76 §1.6" if supply and notification else "")
    raise ValueError("Confirm the alarm appliance listing and a suitable mounting box for the location "
                     "under 28 31 76 and 26 05 33 §2.5"+check)
  if (station or notification) and not wet:
    if station:
      clause(alarms, "2.2", "DOUBLE-ACTION")
      include("double-action station", options("APPLIANCE", ["FIRE-ALARM", "MANUAL-STATION"],
                                               ["DOUBLE ACTION"]))
    else:
      clause(alarms, "2.1", "VISIBLE", "OUTLET BOX")
      role = "AUDIBLE-VISIBLE" if "AUDIBLE" in desc else "VISIBLE"
      if "VISIBLE" not in desc:
        raise ValueError("confirm notification type")
      voltage = _numbers(desc, "V")
      explicit=re.findall(r"\b(\d+)\s*V(?:OLTS?)?\s*(AC|DC)\b",desc)
      if len(explicit)>1:
        raise ValueError("confirm alarm power source before selecting an appliance")
      choices = options("APPLIANCE", ["FIRE-ALARM", role],
                        test=lambda p: voltage <= {int(v) for v in re.findall(r"\b(\d+)\s*V(?:OLTS?)?(?:AC|DC)?\b",p["text"])})
      supply=" ".join(explicit[0]) if explicit else guides.get("supply")
      if supply:
        volts,current=supply.split()
        if not explicit:
          refs.append("UFGS 28 31 76 §1.6")
        rating=volts+" V "+current
        compatible=tuple(k for k in choices if
            re.findall(r"\b(\d+)\s*V(?:OLTS?)?\s*(AC|DC)\b",products[k]["text"])==[(volts,current)]
            and not re.search(r"\b(?:NOT|EXCEPT|EXCLUDING|LESS)\b",products[k]["text"]))
        if any("bands" in products[k] for k in compatible):
          include(role, compatible)
        else:
          source="The schedule specifies" if explicit else "The guide defaults to"
          issues.append(f"Unpriced {role} appliance. {source} {rating}. "
                        "Confirm a project exception or obtain a compatible listing. "
                        "Mounting components remain in the estimate.")
          notes.append("Appliance excluded pending supply confirmation.")
      else:
        include(role, choices)
      if len({_v for k in choices for _v in _numbers(products[k]["text"], "V")}) > 1:
        issues.append("Notification voltages differ among " + ", ".join(choices)
                      + ". Confirm supply voltage before ordering.")
    wall()
  elif "JUNCTION" in desc and "BOX" in desc and not wet:
    clause(boxes, "2.8", "FLAT BLANK COVER", "NOT USED")
    include("junction box", square)
    include("flat blank cover", options("COVER", ["DRY"], ["FLAT BLANK", "SQUARE"]))
    if masonry:
      issues.append("Confirm masonry setting for the square junction specified in §2.8.")
  elif "PULL" in desc and "BOX" in desc and not wet:
    clause(boxes, "2.7", "SEPARATE COVER IS NOT REQUIRED")
    def dimensions(s):
      m = re.search(r"(\d+) *[X×] *(\d+) *[X×] *(\d+) *(IN|MM)\b", s)
      return tuple(int(x)*(25 if m[4] == "IN" else 1) for x in m.groups()[:3]) if m else ()
    size = dimensions(desc)
    screw=guides.get("pull")=="screw"
    if screw:
      refs.append("UFGS 26 20 00 §3.1.9.2")
      notes.append("Require documented screw fastening on the pull-box cover.")
    include("pull box with integral cover at scheduled nominal size", options("BOX", ["DRY"],
            ["PULL", "COVER"], lambda p: size and dimensions(p["text"]) == size
            and (not screw or device_standards.screw_cover(p["text"]))))
    notes.append("Match the scheduled nominal metric dimensions to the inch trade size. Cover included.")
  elif "RECEPTACLE" in desc and ("DUPLEX" in desc or "QUADRAPLEX" in desc):
    clause(devices, "2.1", "SPECIFICATION-GRADE")
    general = re.search(r"SPECIFICATION-GRADE RECEPTACLES RATED (\d+) A,? (\d+) V", sections[devices])
    if not general:
      raise ValueError("verify default receptacle rating in the wiring-device section")
    count = 2 if "QUADRAPLEX" in desc else 1
    amp = _numbers(desc, "A") or {int(general[1])}
    volts = _numbers(desc, "V") or {int(general[2])}
    def compatible(p):
      rated_v = _numbers(p["text"], "V")
      return amp == _numbers(p["text"], "A") and volts == rated_v
    if wet and isolated:
      raise ValueError("verify wet listing and isolated grounding together")
    tags, words = ["DRY"], ["DUPLEX"]
    if isolated:
      clause(devices, "2.2", "INSULATED EQUIPMENT GROUNDING CONDUCTOR")
      tags.append("ISOLATED-GROUND")
      include("additional insulated grounding conductor", options("ACCESSORY", ["ISOLATED-GROUND"],
                                                                  ["INSULATED", "CONDUCTOR"]), count)
    elif wet or "GROUND-FAULT" in desc or "GFCI" in desc:
      tags = ["WET", "GFCI", "WEATHER-RESISTANT"] if wet else ["DRY", "GFCI"]
      if not wet:
        clause(devices, "2.4", "FEED-THROUGH")
        notes.append("Verify feed-through capability with the manufacturer before release.")
    else:
      tags.append("GENERAL")
      words.append("SPEC GRADE")
    include("scheduled receptacle", options("DEVICE", tags, words, compatible), count)
    if count > 1:
      issues.append("Quadraplex priced as two adjacent single-device assemblies. "
                    "Confirm grouping and the mounting detail before release.")
    if not wet and "SECTIONAL-TYPE DEVICE PLATES ARE NOT PERMITTED" in sections[devices]:
      refs.append(devices+" §2.5")
      if not options("COVER",["DRY"],["DEVICE","PLATE"]):
        issues.append(f"Allow {count} non-sectional device plate(s) per location. "
                      "No corresponding catalogue price. Exclude from subtotal.")
    if branch == "EMERGENCY":
      clause(devices, "3.2", "SEPARATE OUTLET BOX")
      notes.append("Dedicated outlet box for this branch. No shared boxes.")
      if record.get("colour") and not any(record["colour"].upper() in products[k]["text"] for k in parts[-1][0]):
        issues.append("Confirm the scheduled finish. Catalogue descriptions do not state that colour.")
    if condition != "DAMP":
      nboxes = count
      wall(nboxes)
      if wet:
        notes.append("Weather-resistant receptacle on a dry wall. Use the box and ring rule for "
                     "the host construction. Confirm hood mounting with the supplier.")
    if wet:
      clause(boxes, "2.5", "GASKETED", "EXTRA-DUTY")
      clause(devices, "2.3", "WET LOCATIONS", "WHILE-IN-USE")
      clause(devices, "2.5", "GASKETED")
      hood = options("COVER", ["WHILE-IN-USE", "EXTRA-DUTY"], ["GASKETED"])
      if hood:
        include("extra-duty while-in-use hood", hood, count)
      elif "CATALOGUE CARRIES NO WHILE-IN-USE HOOD" in documents:
        notes.append("Gasketed, hinged, lockable weather-resistant extra-duty while-in-use hood required. "
                     "No catalogue line per brief.")
      else:
        issues.append("Required extra-duty while-in-use hood has no priced listing.")
      missing = [("wet-location box", options("BOX", ["WET"])),
                 ("gasketed wet-location plate", options("COVER", ["WET"], ["GASKETED", "PLATE"]))]
      for label, suitable in (missing if condition == "DAMP" else []):
        if suitable:
          include(label, suitable, count)
        else:
          issues.append(f"Seek an approved {label}. No catalogue listing. Excluded from pricing.")
  else:
    raise ValueError("no supported assembly for " + desc[:100])
  if rated:
    clause(boxes, "2.4", "INTUMESCENT")
    clause(fire, "2.1", "INTUMESCENT")
    include("listed firestop pad", options("ACCESSORY", ["RATED-ASSEMBLY", "FIRESTOP"],
                                             ["INTUMESCENT", "PAD"]), nboxes)
  return finish()


def _band(product, required):
  for low, high, rate, span in product["bands"]:
    if low <= required and (high is None or required <= high):
      return rate, span
  raise ValueError("required quantity lies outside the price bands")


def price(documents, schedule, counts, guides=None):
  """Price complete mark/condition pairs only. Check issues before relying on the subtotal."""
  rows, notes, issues, ledger = [], [], [], {}
  result = dict(rows=rows, total="", notes=notes, issues=issues, items=ledger, complete=False)
  try:
    products, rules, spare, sections, texts = _read(documents)
  except (ValueError, AttributeError, TypeError) as exc:
    issues.append(str(exc))
    return result
  if (not isinstance(counts, dict) or not isinstance(schedule, dict)
      or any(not isinstance(pair, tuple) or len(pair) != 2
             or not all(isinstance(x, str) and x for x in pair)
             or type(n) is not int or not 0 <= n <= 10**8 for pair, n in counts.items())):
    issues.append("Provide a schedule and nonnegative integer counts by mark and condition.")
    return result
  groups = Counter()
  scoped = {}
  for pair, n in sorted(counts.items()):
    if not n:
      continue
    mark, condition = pair
    label = f"{mark} / {condition}"
    if mark not in schedule:
      issues.append(f"{label} absent from the supplied schedule.")
      continue
    try:
      parts, references, details, review = _assembly(schedule[mark], condition, products, rules, sections, texts,guides)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
      issues.append(f"{label} omitted. {exc}. Review schedule and Section 26 05 33 §3.2.")
      continue
    scoped[pair] = parts, references, details
    for offers, factor in parts:
      groups[offers] += n*factor
    issues.extend(label + " — " + reason for reason in review)
  # Consolidate interchangeable items before comparing all-units price breaks.
  chosen = {offers:min(offers, key=lambda k: (_band(products[k], qty)[0], k))
            for offers, qty in groups.items()}
  demand = Counter()
  pair_items = {}
  for pair, (parts, references, details) in scoped.items():
    per_device = Counter()
    for offers, factor in parts:
      per_device[chosen[offers]] += factor
    pair_items[pair] = per_device
    for key, factor in per_device.items():
      demand[key] += counts[pair]*factor
    lines = ", ".join(f"{n} × {key}" for key, n in sorted(per_device.items()))
    notes.append(f"{pair[0]} / {pair[1]} ({counts[pair]}): {lines} per device. "
                 + "26 05 33 §3.2, " + ", ".join(references) + ". " + " ".join(details))
  if not demand:
    if not issues:
      issues.append("No positive device quantities supplied. Verify the census.")
    return result
  for key, required in sorted(demand.items()):
    item = products[key]
    rate, band = _band(item, required)
    carton = item["carton"]
    buy = int((Decimal(required)*(100+spare)/(100*carton)).to_integral_value(
        rounding=ROUND_CEILING))*carton
    ledger[key] = dict(required=required, purchased=buy, carton=carton, band=band,
                       rate=f"{rate:.2f}", source=item["source"], rate_source=item["rate_source"])
  def line(key, mark, condition, qty):
    item = products[key]
    price_text = ledger[key]["rate"]
    amount = Decimal(price_text)*qty
    rows.append([key, item["description"], mark, condition, qty, item["unit"], price_text, f"{amount:.2f}"])
    return amount
  total = Decimal(0)
  for pair, components in pair_items.items():
    for key, factor in sorted(components.items()):
      total += line(key, *pair, counts[pair]*factor)
  for key, entry in ledger.items():
    line(key, "(PURCHASE)", "(STOCK)", entry["purchased"])
  notes.append(f"Criteria §§3.3 and 4, owner's requirements §§4–5. Aggregate required quantities by item. "
               f"Use each price-list line's own band on both row types. Allow {spare}% spare on each "
               "catalogue line and round up to a whole carton. Only attribution extensions enter the basket.")
  if "THE BANDS ARE" in texts:
    notes.append("The generic breaks in the criteria differ from the issued price list. "
                 "Use the individual breaks in that list as directed by the pricing method.")
  if any(products[k]["kind"] == "LABOUR" for k in ledger):
    notes.append("The purchase convention covers each catalogue item including installation allowances. "
                 "The labour purchase quantity is an allowance, not additional installed devices.")
  if issues:
    notes.append("Provisional basket. Resolve the listed qualifications and unpriced items before procurement.")
  result.update(total=f"{total:.2f}", complete=not issues,spare=str(spare))
  return result
