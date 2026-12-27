"""Translate repeated sheet instructions to unique door and equipment allowances."""
from collections import Counter
import re


def bay(layout,x,y):
  xs,ys=layout["axes"]["x"],layout["axes"]["y"]
  l,t,r,b=layout["frame"]
  if not l<=x<r or not t<=y<b:
    raise ValueError("location outside registered view")
  # Axis ties go to the west or south for the summary. Flag them separately.
  axis=any(abs(p-x)<=3 for p in xs) or any(abs(p-y)<=3 for p in ys)
  i=sum(x>p+3 for p in xs)
  j=1+sum(y<p-3 for p in ys)
  return "ABCDEFGHJKLMNPQRSTUVWXYZ"[i]+str(j),axis


def exits(project,layout,note,refs,hatches):
  match=re.fullmatch(r"PROVIDE (?:ONE|1) (VISIBLE|AUDIBLE-VISIBLE) NOTIFICATION APPLIANCE "
                     r"(?:ON THE WALL )?AT EACH (?:EXIT|EGRESS) DOOR\. NOT SHOWN\.",note)
  if not match:
    return
  source=[s for s,n in refs if re.search(r"fire[_ -]+alarm",project["plans"][s],re.I)]
  candidates=[m for m,item in project["schedule"].items() if
              item["description"].startswith("APPLIANCE, NOTIFICATION, "+match[1]+",")
              and item["mounting"]=="WALL" and m not in project["enforced"]]
  doors=layout.get("doors",{})
  if len(source)!=1 or len(candidates)!=1 or not doors or len({n for s,n in refs})!=1:
    return
  mark=candidates[0]
  if any(type(row.get("egress")) is not bool for row in doors.values()):
    return
  rows=[]
  review=[]
  for label,row in sorted(doors.items()):
    if not row["egress"]:
      continue
    if row.get("matches")!=1 or not row.get("wall"):
      return
    x,y=row["wall"]
    near=[pattern for key,(pos,pattern) in layout["walls"].items()
          if abs(pos-(x if key.startswith('X') else y))<=2]
    if len(near)!=1 or near[0] not in hatches or row.get("pattern") not in (None,near[0]):
      return
    loc,edge=bay(layout,x,y)
    material=hatches[near[0]]
    rows.append((source[0],loc,material,mark))
    risk=[]
    if row.get('dotted'):risk.append("check damp boundary")
    if row.get('support',0)>2:risk.append("distant wall support")
    if edge:risk.append("axis")
    review.append(f"{label} {loc} {material}"+(" ("+", ".join(risk)+")" if risk else ""))
  if rows:
    return rows,("Allow one "+mark+" at each affirmative egress row, under the construction of "
                 "the wall containing the door. Door labels locate openings approximately. "
                 "Confirm moisture exposure at entrances. "+", ".join(review)+".")


def plant(project,layout,note,refs):
  fields=layout.get('equipment',{})
  if not fields or not fields.get("background"):
    return
  receptacle=re.fullmatch(r"PROVIDE (?:ONE|1) WEATHER-RESISTANT RECEPTACLE WITH (?:AN? )?"
                 r"EXTRA-DUTY WHILE-IN-USE COVER WITHIN (\d+(?:\.\d+)?) M OF EACH CRAH UNIT\. NOT SHOWN\.",note)
  floor=re.fullmatch(r"PROVIDE (?:ONE|1) FLOOR BOX IN THE ACCESS FLOOR AT EACH PDU\. NOT SHOWN\.",note)
  if receptacle:
    kind="CRAH"
    candidates=[m for m,item in project["schedule"].items() if
                all(x in item["description"] for x in ("RECEPTACLE","WEATHER-RESISTANT","WHILE-IN-USE"))
                and m not in project["enforced"]]
    code="DRY-STUD"
    if (not re.search(r"DRY-STUD\s+where the note names none",project["documents"]["task.md"],re.I)
        or code not in project["walls"] or not 0<float(receptacle[1])<100):
      return
    basis=(f"Allow a weather-resistant receptacle within {receptacle[1]} m of each {kind}. "
           "No wall named. Apply the keyed default. Extra-duty hood required, absent from catalogue.")
  elif floor:
    kind="PDU"
    candidates=[m for m,item in project["schedule"].items() if
                "BOX" in item["description"] and "FLOOR" in item["description"] and
                project["enforced"].get(m)=="ACCESS-FLOOR"]
    code="ACCESS-FLOOR"
    basis="Allow a recessed floor box at each PDU per the scheduled access-floor mounting."
  else:
    return
  if len(candidates)!=1 or len({n for s,n in refs})!=1:
    return
  mark=candidates[0]
  boxes=fields["background"][kind]["blocks"]
  if not boxes or len(boxes)!=len(fields[kind]):
    return
  bounds={}
  for sheet,n in refs:
    views=layout["sheets"].get(sheet,[])
    if (len(views)!=1 or views[0].get("quality")!="multi" or not views[0].get("bounds")
        or sheet in bounds or "power" not in project["plans"][sheet].lower()):
      return
    bounds[sheet]=views[0]["bounds"]
  rows=[]
  uncertain=[]
  for x,y,w,h in boxes:
    owners=[s for s,(l,t,r,b) in bounds.items() if l<=x<r and t<=y<b]
    if len(owners)!=1:
      return
    sheet=owners[0]
    loc,edge=bay(layout,x,y)
    rows.append((sheet,loc,code,mark))
    if edge:
      uncertain.append(f"{sheet} {loc} ({x:g}, {y:g})")
  unclear=len(fields["indirect"].get(kind,[]))
  basis+=f" {len(rows)} × {mark} based on {fields['sheet']} equipment outlines, {unclear} inferred from the repeated layout. "
  basis+=("The partition background agrees in count. Use its centers for bay and power view allocation only. "
          "Do not infer outlet coordinates from equipment centers. Verify differences between the equipment plan, "
          "schedules and screened backgrounds before procurement.")
  if uncertain:
    basis+=" Check the bay at the column line for "+", ".join(uncertain)+"."
  return rows,basis


def combine(lines):
  grouped=Counter()
  for row in lines:
    if isinstance(row,tuple):
      grouped[row]+=1
    else:
      sheet,loc,code,pair=row.split()
      mark,n=pair.split("=")
      grouped[sheet,loc,code,mark]+=int(n)
  return "\n".join(f"{s} {b} {c} {m}={n}" for (s,b,c,m),n in sorted(grouped.items()))
