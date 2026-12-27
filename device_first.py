"""Compile a provisional bill when the printed key and device plans agree."""
from collections import Counter
import re

import device_allowances
import device_changes


def opening(project):
  survey=project["survey"]
  brief=project["documents"].get("task.md","")
  if not re.search(r"\b(?:write|save)\s+(?:a\s+)?first\s+(?:complete\s+)?version\b",brief,re.I):
    return
  layout=survey["layout"]
  points=survey["entries"]
  key=layout.get("legend",{})
  if (not key or not survey["mapped"] or not points or project.get("last") or
      not isinstance(key.get("key"),str) or not isinstance(key.get("evidence"),str) or
      not 12<=len(key["evidence"])<=1500 or
      set(survey["mapped"].values())!=project["schedule"].keys() or
      any((x["mark"]!=survey["mapped"].get(x["row"]) or not x["mark"])
          for x in points)):
    return
  names=[p for p in project["sheets"].values() if "partition" in p.lower()]
  legends=[p for p in project["sheets"].values() if "legend" in p.lower()]
  if len(names)!=1 or len(legends)!=1:
    return
  combos=key["key"].split()
  conditions={k for k in project["walls"]}
  if (len(combos)!=len(conditions) or {v.partition("=")[2] for v in combos}!=conditions or
      not all(re.fullmatch("[a-z]+=[A-Z0-9-]+",v) for v in combos)):
    return
  # Require independent fits on the same sheet before borrowing its scale.
  evidence=[]
  for sheet,page in survey["pages"].items():
    fits=layout["sheets"].get(sheet,[])
    if (page.get("error") or len(fits)!=len(page["views"]) or not fits or
        any(v.get("quality") not in ("multi","single") for v in fits) or
        not any(v.get("quality")=="multi" for v in fits)):
      return
    evidence.append(f"{sheet} ({len(fits)})")
  if any(p["quality"] not in ("multi","single") for p in points):
    return
  counts=Counter(p["sheet"] for p in points if p["bay"]!="?")
  if set(counts)!=set(project["plans"]) or sum(counts.values())<.9*len(points):
    return
  weak=[p["id"] for p in points if p["broken"] and p["score"]<.98]
  details=("Provisional quantities from plotted devices and the allowances identified below. See "+legends[0]+" and the mounting schedule "+project["source"]+
           ". Registered views by sheet — "+", ".join(evidence)+". Single-anchor views borrow a scale "
           "from other details on that sheet. Broken outlines require at least 98% two-way proximity. "
           "Check enlarged views, match lines and the tentative marks against the sheets before purchase.\n\n"
           "Partition sheet "+names[0]+". "+key["evidence"])
  hatches=dict(x.split("=") for x in combos)
  extra,method,pending=keynotes(project,layout,hatches)
  applied=None
  correction=device_changes.substitution(project,layout,hatches)
  if correction:
    removed,added,explanation,applied=correction
    extra.extend(added)
    weak+=removed
    details+="\n\n"+explanation
  if method:
    details+="\n\n"+method
  questions=["Unlabelled shapes without a unique legend match carry no quantity. "
             "Check all changes against the issue block and confirm any remaining keynote quantities."]
  if pending:
    questions.append("### Keyed work to reconcile\n\n"+pending)
  for row,rec in survey["labels"].items():
    if rec.get("unique")!=rec["mark"]:
      questions.append(f"Check legend row {row}. The schedule-wide assignment gives "
                       f"{rec['unique']}, the nearest isolated label gives {rec['mark']}.")
  for path in sorted(project["documents"]):
    if path.startswith("addenda/") and path!=applied:
      questions.append(f"Review {path} against the affected views. Changes pending confirmation.")
  return dict(counts=device_allowances.combine(extra),evidence=details,unresolved="\n\n".join(questions),
              hatches=key["key"],single=True,fragments=True,omit=weak)


def guide(project):
  fields=project["estimate"]["fields"]
  return ("Keep the priced ZIP in place. Check the keyed notes and latest revision against the drawings. "
          "Use inspect_takeoff for IDs. Revise the ZIP with write_takeoff. Omitted fields persist. "
          "Enter only unplotted allowances and replacement quantities in counts, all together. "
          "Use omit for deletions. Current exclusions "+str(fields["omit"])+". "
          "Existing extras to retain unless superseded:\n"+(fields["counts"] or "None")+"\n"
          +"Recorded adjustments and assumptions:\n"+fields["evidence"][-1900:]+"\n"
          +fields["unresolved"][:1250]+"\n"
          "Do not repeat the survey, pack the ZIP again or create loose files. "
          "If no change is supported, report the outstanding checks.")


def keynotes(project,layout,hatches):
  groups={}
  for sheet,result in layout.get("notes",{}).items():
    for item in result.get("items",[]):
      if item["score"]<.81 or item["margin"]<.008 or sheet not in project["plans"]:
        continue
      groups.setdefault(item["text"],[]).append((sheet,item["id"]))
  if not groups or len(groups)>20:
    return [], "", ""
  rows=[]
  included=[]
  pending=[]
  used=set()
  for note,refs in groups.items():
    source=", ".join(f"{s} note {n}" for s,n in refs)
    result=bay_devices(project,layout,note,refs,hatches)
    if result:
      category="bay"
    else:
      result=device_allowances.exits(project,layout,note,refs,hatches)
      category="exit"
      if not result:
        result=device_allowances.plant(project,layout,note,refs)
        category="outlet" if "RECEPTACLE" in note else "floor"
    if result:
      if category in used:
        return [], "", "Check repeated keynote scopes before adding equipment allowances."
      used.add(category)
      additions,basis=result
      rows.extend(additions)
      included.append(f"{source}. {basis}")
    else:
      pending.append(f"{source}. {note.capitalize()}")
  return rows,"\n\n".join(included),"\n\n".join(pending)


def bay_devices(project,layout,note,refs,hatches):
  match=re.fullmatch(r"PROVIDE (?:ONE|1) (VISIBLE|AUDIBLE-VISIBLE) NOTIFICATION APPLIANCE "
                     r"AT EACH STRUCTURAL COLUMN BAY ON THE "
                     r"(NORTH|SOUTH|EAST|WEST)(?: AND (NORTH|SOUTH|EAST|WEST))? WALLS?\. NOT SHOWN\.",note)
  if not match:
    return
  sides=[s for s in match.groups()[1:] if s]
  if len(sides)==2 and set(sides) not in ({"NORTH","SOUTH"},{"EAST","WEST"}):
    return
  candidates=[m for m,item in project["schedule"].items() if
              item["description"].startswith("APPLIANCE, NOTIFICATION, "+match[1]+",")
              and item["mounting"]=="WALL" and m not in project["enforced"]]
  source=[s for s,n in refs if re.search(r"fire[_ -]+alarm",project["plans"][s],re.I)]
  if len(source)!=1 or len(candidates)!=1 or len({n for s,n in refs})!=1:
    return
  mark=candidates[0]
  xs,ys=layout["axes"]["x"],layout["axes"]["y"]
  letters="ABCDEFGHJKLMNPQRSTUVWXYZ"
  if any(not 2<=len(seq)<len(letters) or seq!=sorted(set(seq)) for seq in (xs,ys)):
    return
  # Outside wall to first structural axis and last axis to outside wall are end bays.
  nx,ny=len(xs)+1,len(ys)+1
  info=[]
  rows=[]
  for side in sides:
    horizontal=side in ("NORTH","SOUTH")
    along=nx if horizontal else ny
    perpendicular=ys if horizontal else xs
    walls=sorted((pos,p) for k,(pos,p) in layout["walls"].items()
                 if k.startswith("Y" if horizontal else "X"))
    if len(walls)<2 or not walls[0][0]<min(perpendicular)<max(perpendicular)<walls[-1][0]:
      return
    first=side in ("NORTH","WEST")
    pattern=walls[0 if first else -1][1]
    code=hatches.get(pattern)
    if not code or code=="DAMP" or code not in project["walls"]:
      return
    homes=[]
    for index in range(along):
      x=index if horizontal else (0 if first else nx-1)
      y=(ny if first else 1) if horizontal else index+1
      bay=letters[x]+str(y)
      rows.append(f"{source[0]} {bay} {code} {mark}=1")
      homes.append(bay)
    info.append(f"{side.lower()} wall {code}, {along} bays ({', '.join(homes)})")
  explanation=(f"Allow one {mark} {match[1].lower()} notification appliance per structural bay on the stated walls. "
               "Count each obligation once on "+source[0]+", including both end bays. "
               +". ".join(info)+f". Initial allowance {len(rows)}. Confirm end bays with the designer.")
  return rows,explanation
