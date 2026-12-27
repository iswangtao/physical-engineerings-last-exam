"""Aggregate reviewed bay counts, price them and assemble the estimate."""
from collections import Counter
import csv
from decimal import Decimal
import io
import re
import zipfile

import device_cost
import device_evidence


def read(project):
  schedule, conditions, clauses, rules = {}, {}, {}, {}
  schedules, manuals = set(), set()
  fields = "description height mounting wiring colour branch spec".split()
  for path,n,header,row in device_cost._tables(project["documents"]):
    if header == ["TYPE MARK","DESCRIPTION","MOUNTING HEIGHT","MOUNTING",
                  "WIRING METHOD","COLOUR","BRANCH","SPEC SECTION"]:
      if (len(row)!=8 or not all(row) or not re.fullmatch("[A-Z][A-Z0-9-]{0,14}",row[0])
          or row[0] in schedule):
        raise ValueError(f"check mark at {path} line {n}")
      schedule[row[0]] = dict(zip(fields,row[1:]))
      schedules.add(path)
    elif path.startswith("criteria/") and len(row)==len(header):
      if header==["CONDITION","HOW IT IS DETERMINED","WHAT THE SPECIFICATION REQUIRES","SOURCE"]:
        table = conditions
      elif header==["ID","","REQUIREMENT","SOURCE"] and row[1].lower() in ("hard","soft"):
        table = clauses
      elif header==["","CONVENTION","SOURCE"]:
        table = rules
      else:
        continue
      if not all(row) or row[0] in table:
        raise ValueError("ambiguous criteria")
      table[row[0]] = row[1:]
      manuals.add(path)
  manual = device_cost._one(manuals,"criteria manual")
  source = device_cost._one(schedules,"mounting schedule")
  if (not 1<=len(schedule)<=100 or not 1<=len(conditions)<=24 or not rules
      or not 1<=len(clauses)<=80 or not all(
          x in project["documents"]["task.md"] for x in ("EMERGENCY","ACCESS-FLOOR","IG","CEILING"))):
    raise ValueError("check counting and mounting conventions")
  project.update(schedule=schedule,conditions=conditions,clauses=clauses,
                 rules=rules,manual=manual,source=source)
  enforced = {}
  for mark,record in schedule.items():
    fixed = forced(record)
    if fixed:
      if fixed not in conditions:
        raise ValueError("check scheduled condition")
      enforced[mark] = fixed
  project["enforced"] = enforced
  project["walls"] = sorted(set(conditions)-{"EMERGENCY","ACCESS-FLOOR","IG","CEILING"})
  project["plans"] = {s:name for s,name in project["sheets"].items()
                      if "plan" in name.lower() and re.search("device|enlarged",name,re.I)}
  if not project["plans"]:
    raise ValueError("no device plans")


def forced(row):
  options = []
  if row["branch"].upper()=="EMERGENCY":
    options.append("EMERGENCY")
  if re.search(r"\bISOLATED[ -]GROUND\b",row["description"],re.I):
    options.append("IG")
  if row["mounting"].upper()=="IN ACCESS FLOOR":
    options.append("ACCESS-FLOOR")
  if row["mounting"].upper()=="CEILING" or all(
      word in row["description"].upper() for word in ("DETECTOR","DUCT","SMOKE")):
    options.append("CEILING")
  if len(options)>1:
    raise ValueError("ambiguous schedule precedence")
  return next(iter(options),None)


def describe(project):
  return ("Compile the ZIP with write_takeoff. Supply the actual drawing observations, including "
          "keyed additions and revisions, no price rows needed. A count line has a sheet, bay, "
          "wall condition and one or more MARK=QTY separated by spaces. Use AUTO only for "
          "schedule overrides. Scheduled marks " + ", ".join(project["schedule"])
          + ". Automatic overrides " + ", ".join(k+" "+v for k,v in project["enforced"].items())
          + ". Other conditions " + ", ".join(project["walls"]) + ". Plans "
          + ", ".join(project["plans"]) + ". Verify the legend, omissions, match lines and "
          "undrawn notes before relying on the estimate. Omitted fields retain their last saved values.")


def text(value, limit):
  if (not isinstance(value,str) or not 1<=len(value.strip()) or len(value)>limit
      or any(ord(c)<32 and c not in "\t\n\r" for c in value)):
    raise ValueError(f"supply nonblank text up to {limit} characters")
  return value.strip()


def parse(project, counts):
  locations = {}
  for n,line in enumerate(text(counts,40000).splitlines(),1):
    if not line.strip():
      continue
    words = line.upper().split()
    if len(words)<4:
      raise ValueError(f"line {n} requires SHEET BAY CONDITION MARK=QTY")
    sheet,bay,condition,*pairs = words
    if sheet not in project["sheets"] or not re.fullmatch("[A-Z]{1,3}[1-9][0-9]{0,2}",bay):
      raise ValueError(f"line {n} requires an issued sheet and a letter-number structural bay")
    if re.search(r"(?:^|[_ -])(?:legend|schedules?|notes)(?:[_ .-]|$)",project["sheets"][sheet],re.I):
      raise ValueError(f"line {n} cannot count from legends, schedules or notes")
    if condition not in project["conditions"] and condition!="AUTO":
      raise ValueError(f"line {n} needs a condition from the manual")
    for pair in pairs:
      mark,_,qty = pair.partition("=")
      if mark not in project["schedule"] or not re.fullmatch("[1-9][0-9]{0,4}",qty):
        raise ValueError(f"line {n} needs a scheduled mark and positive whole quantity")
      override = project["enforced"].get(mark)
      actual = override or condition
      if not override and condition not in project["walls"]:
        raise ValueError(f"line {n} needs a wall or damp condition for {mark}")
      if override and condition not in ("AUTO",override,*project["walls"]):
        raise ValueError(f"line {n} requires {override} for {mark}")
      key = (sheet,mark,bay,actual)
      if key in locations:
        raise ValueError(f"combine duplicate observations for {' '.join(key)}")
      locations[key] = int(qty)
  if not locations or len(locations)>2000 or sum(locations.values())>10**6:
    raise ValueError("check census size")
  return locations


def csv_bytes(columns,rows):
  stream = io.StringIO(newline="")
  writer = csv.writer(stream,lineterminator="\n")
  header = columns.split()
  writer.writerow(header)
  for row in rows:
    if len(row)!=len(header) or any(not str(x).strip() for x in row):
      raise ValueError("empty or incomplete estimate row")
    writer.writerow(row)
  return stream.getvalue().encode()


def reconcile(counts,bill):
  pairs,seen = set(),set()
  required,stock = Counter(),{}
  total = Decimal(0)
  for key,_,mark,cond,n,_,rate,amount in bill["rows"]:
    if ((key,mark,cond) in seen or n<=0 or type(n) is not int
        or rate!=bill["items"][key]["rate"] or Decimal(rate)*n!=Decimal(amount)):
      raise ValueError(f"review line {key}")
    seen.add((key,mark,cond))
    if mark=="(PURCHASE)" and cond=="(STOCK)":
      stock[key] = n
      continue
    if (mark,cond) not in counts or n%counts[mark,cond]:
      raise ValueError("check assembly attribution")
    required[key]+=n
    pairs.add((mark,cond))
    total+=Decimal(amount)
  if (not stock or stock.keys()!=required.keys() or stock.keys()!=bill["items"].keys()
      or total!=Decimal(bill["total"])):
    raise ValueError("review purchase lines and basket")
  for key,info in bill["items"].items():
    minimum = Decimal(required[key])*(100+Decimal(bill["spare"]))/100
    if (not stock[key]-info["carton"]<minimum<=stock[key] or
        info["required"]!=required[key] or info["purchased"]!=stock[key]
        or stock[key]<required[key] or stock[key]%info["carton"]):
      raise ValueError("check cartons and demand for "+key)
  return sorted(set(counts)-pairs)


def tables(project, locations, bill, evidence, unresolved):
  marks = project["schedule"]
  totals,sheets,conditions,by_pair = Counter(),Counter(),Counter(),Counter()
  for (sheet,mark,bay,condition),qty in locations.items():
    totals[mark]+=qty
    sheets[mark,sheet]+=qty
    conditions[condition]+=qty
    by_pair[mark,condition]+=qty
  missing = reconcile(by_pair,bill)
  active = [s for s in project["plans"] if any(t==s for m,t in sheets)]
  absent = sorted(set(project["plans"])-set(active))
  zero = [mark for mark in marks if not totals[mark]]
  caveats = list(bill["issues"])
  if absent:
    caveats.append("No observations entered on "+", ".join(absent)+". Confirm coverage.")
  if zero:
    caveats.append("Check for missed symbols before releasing marks with no observations.")
  if missing:
    caveats.insert(0,"Excluded from price pending listed assemblies — "+", ".join(
        f"{m} {c} ({by_pair[m,c]})" for m,c in missing)+".")
  split = lambda table,mark: ", ".join(f"{s} ({n})" for (m,s),n in sorted(table.items()) if mark==m) or "—"
  total = bill["total"]
  coverage = "Partial basket" if missing or not bill["complete"] else "Basket"
  review = "Review outstanding items before procurement." if caveats else "Verify against the issued drawings."
  basis = ["# Electrical device estimate","",
           f"{coverage} total **${total}** for the attributed work. {review}",
           "", "## Drawing census and governing issue", "", evidence,
           "", "## Unresolved symbols and locations", "", unresolved,
           "", "## Counting method", "", "Source — "+project["manual"]+" §1.", ""]
  basis += ["- "+key+" — "+rule for key,(rule,ref) in project["rules"].items()]
  basis += ["", "## Device quantities and mounting", "",
            "Sheet quantities include any keyed allowances entered by bay. "
            "An unobserved mark carries zero pending coverage review. Heights are to centre as scheduled in "
            +project["source"]+".", "",
            "| Mark | Quantity | Sheet counts | Condition split | Mounting | Height |",
            "|---|---:|---|---|---|---|"]
  for mark,row in marks.items():
    basis.append(f"| {mark} | {totals[mark]} | {split(sheets,mark)} | {split(by_pair,mark)} | "
                 f"{row['mounting']} | {row['height']} |")
  basis += ["", "## Location and specification checks", "",
            "Schedule assignments take priority, including ceiling treatment of duct smoke detectors. "
            "For other drawn devices apply the damp boundary, then the nearest wall centreline. "
            "Use the named wall for a keyed allowance, otherwise dry stud. "
            "Check any opposite-face boxes for the specified separation before rough-in.", ""]
  for cond,qty in sorted(conditions.items()):
    rule,req,ref = project["conditions"][cond]
    basis.append(f"- {cond} ({qty}) — {rule}. {req}. {ref}")
  basis += ["","## Assemblies and purchase calculation",""]+["- "+s for s in bill["notes"]]
  basis += ["","| Item | Required | Band | Unit rate | Carton | Buy | Rate source |",
            "|---|---:|---|---:|---:|---:|---|"]
  for item,r in sorted(bill["items"].items()):
    basis.append(f"| {item} | {r['required']} | {r['band']} | {r['rate']} | {r['carton']} | "
                 f"{r['purchased']} | {r['rate_source']} |")
  if caveats:
    basis += ["","## Outstanding checks and exclusions",""]+["- "+s for s in caveats]
  register = requirements(project,totals,conditions,sheets,by_pair,bill,zero,missing,evidence,unresolved)
  files = {
      "takeoff.csv":csv_bytes("type_mark description quantity",
          [[m,r["description"],totals[m]] for m,r in marks.items()]),
      "locations.csv":csv_bytes("sheet type_mark grid_bay condition count",
          [[*k,n] for k,n in sorted(locations.items())]),
      "bom.csv":csv_bytes("line_item description for_type_mark condition quantity unit unit_price extended_price",
                          bill["rows"]),
      "register.csv":csv_bytes("family document clause value how_satisfied",register),
      "basis.md":("\n".join(basis)+"\n").encode()}
  brief = (f"{sum(totals.values())} devices in {len(locations)} location rows. "
           f"{len(bill['items'])} purchasing lines. {coverage} ${total}. "
           f"{len(register)} criteria. {review}\n"
           + ", ".join(f"{m} {totals[m]}" for m in marks)
           + "\n" + "\n".join(caveats)[:1600])
  return files,brief


def requirements(project,totals,conditions,sheets,by_pair,bill,zero,missing,evidence,unresolved):
  readings = ", ".join(f"{m} {totals[m]}" for m in project["schedule"])
  devices = ", ".join(f"{c} {n}" for c,n in sorted(conditions.items()))
  items = bill["items"]
  record = "See basis.md, drawing census and governing issue. "+evidence[:300]
  count = lambda code: f"{conditions[code]} {code}"
  values = {
      "E-01": (readings, "Sum the bay totals by mark. Review the census in basis.md."),
      "E-02": (f"{len(totals)} observed marks", "Retain every schedule row in takeoff.csv."),
      "E-03": (", ".join(zero) or "No zero rows", "Use zero for marks without counts."),
      "E-04": ("No off-schedule rows", "Only marks from the issued schedule can enter the count."),
      "E-04b": (unresolved[:400], "See unresolved symbols and locations in basis.md."),
      "E-05": (f"{len(sheets)} sheet and mark totals", record),
      "E-06": ("Keyed allowances",record),
      "E-07": ("Issue review",record),
      "E-08": ("Enlarged plan coverage",record),
      "E-09": (", ".join(sorted({s for m,s in sheets})), "Group each sheet by mark, bay and condition."),
      "E-10": (f"{len(by_pair)-len(missing)} of {len(by_pair)} pairs priced",
               "Multiply location totals by the assembly quantities in basis.md. Check omitted pairs."),
      "E-11": (devices, "Use schedule overrides before the entered wall and damp conditions."),
      "E-12": (f"{len(items)} catalogue lines", "See assembly references, assumptions and exclusions in basis.md."),
      "E-13": (count("DAMP"), "Check wet listings and the extra-duty hood. See any unpriced accessories in basis.md."),
      "E-14": (count("RATED-2HR"), "Check pad allowance and verify separation at opposite faces on site."),
      "E-15": (", ".join(k+" "+v["height"] for k,v in project["schedule"].items()),
               "Schedule to centre of device or outlet. See basis.md."),
      "E-16": (count("IG"), "Allow one extra insulated grounding conductor per isolated device."),
      "E-17": (count("EMERGENCY"), "Keep boxes on the emergency branch separate."),
      "E-18": (f"{len(items)} stock rows",f"Add {bill['spare']}% to each item before carton rounding."),
      "E-19": (f"{sum(r['purchased']//r['carton'] for r in items.values())} cartons",
               "Round each item up separately. See quantity and carton matrix in basis.md."),
      "E-20": ("Required quantities", "Apply each price-list line's own breaks under §4.3 to both row kinds."),
      "E-21": ("USD "+bill["total"], "Multiply quantity by unit price. Add attribution rows only per §4.5."),
      "E-22": ("Census, issues and scope", "See basis.md, counting method and drawing references.")}
  rows = []
  for code,(severity,rule,ref) in project["clauses"].items():
    value,method = values.get(code,("Pending review",rule))
    doc = ref.split(";")[0].split(":")[0].strip().rstrip(".")
    if not doc or doc.casefold().startswith("this manual"):
      doc = project["manual"]
    rows.append([code,doc,code+" — "+rule,value,method])
  return rows


def compile_estimate(project,counts,evidence,unresolved,hatches=None,omit=None,fragments=False,single=False):
  locations = Counter()
  details = ""
  if hatches is not None:
    locations,details = device_evidence.reviewed(project,hatches,[] if omit is None else omit,fragments,single)
  elif omit is not None or fragments or single:
    raise ValueError("survey options require confirmed hatch assignments")
  if not locations or counts!="":
    locations.update(parse(project,counts))
  evidence = text(evidence,90000)+details
  unresolved = text(unresolved,6000)
  quantities = Counter()
  for (sheet,mark,bay,condition),qty in locations.items():
    quantities[mark,condition]+=qty
  docs = {k:v for k,v in project["documents"].items() if k!="README.md"}
  bill = device_cost.price(docs,project["schedule"],quantities,project.get("guide_rules"))
  if not bill["rows"]:
    raise ValueError("cannot price this count. "+" ".join(bill["issues"])[:900])
  files,brief = tables(project,locations,bill,evidence,unresolved)
  stream = io.BytesIO()
  with zipfile.ZipFile(stream,"w") as bundle:
    for name,data in files.items():
      bundle.writestr(zipfile.ZipInfo(name),data,compress_type=zipfile.ZIP_DEFLATED)
  with zipfile.ZipFile(stream) as bundle:
    if {k:bundle.read(k) for k in bundle.namelist()}!=files:
      raise ValueError("archive round trip failed")
  return stream.getvalue(),brief
