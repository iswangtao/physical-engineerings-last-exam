"""Apply a dated substitution only at surveyed ordinary receptacles within the revision cloud."""
from datetime import date
import re


def substitution(project,layout,hatches):
  notices=[(k," ".join(s.replace("*","").upper().split())) for k,s in project["documents"].items()
           if k.startswith("addenda/")]
  if len(notices)!=1 or len(layout.get("clouds",{}))!=1:
    return
  path,text=notices[0]
  sheet,graphic=next(iter(layout["clouds"].items()))
  tag=graphic.get("tag")
  title=graphic.get("revisions")
  if not tag or not title or not title.get("rows"):
    return
  issue=title["rows"][0]
  if issue["number"]!=tag["number"] or "power" not in project["plans"][sheet].lower():
    return
  issued=re.findall(r"DATE OF THIS ADDENDUM: (\d{4}-\d\d-\d\d)\b",text)
  area=set(re.findall(r"\bGRID BAY ([A-Z]{1,3}[1-9]\d{0,2})\b",text))
  ref=re.findall(r"\bCLOUDED AND TAGGED REVISION (\d+)\b",text)
  if len(issued)!=1 or len(area)!=1 or ref!=[str(tag["number"])]:
    return
  try:
    if date.fromisoformat(issued[0])<=date.fromisoformat(issue["date"]):
      return
  except ValueError:
    return
  if (len(re.findall(r"\bDELETE\b",text))!=1 or len(re.findall(r"\bADD\b",text))!=1 or
      not re.search(r"\bDELETE THE DUPLEX RECEPTACLES SHOWN AT THAT LOCATION\.",text)
      or re.search(r"\b(NOT|EXCEPT|CANCEL|VOID|IGNORE|DISREGARD|WITHDRAW)\b",text)):
    return
  change=re.search(r"\bADD, AT THE POSITIONS OF THE ([A-Z, ]+?) DELETED RECEPTACLES "
                   r"MEASURED FROM THE (SOUTH|NORTH|WEST|EAST), ONE QUADRAPLEX RECEPTACLE EACH\b",text)
  if not change:return
  order="FIRST SECOND THIRD FOURTH FIFTH SIXTH SEVENTH EIGHTH NINTH TENTH".split()
  selected=re.split(r"(?:, |,? AND )",change[1])
  if not all(s in order for s in selected) or len(set(selected))!=len(selected):return
  def marks(style):
    return [m for m,info in project["schedule"].items() if
            re.fullmatch(r"RECEPTACLE, "+style+r", \d+ A, \d+ V, WALL-MOUNTED",info["description"])
            and info["branch"]=="NORMAL" and m not in project["enforced"]]
  old,new=marks("DUPLEX"),marks("QUADRAPLEX")
  if len(old)!=1 or len(new)!=1:return
  bay=next(iter(area))
  l,t,r,b=graphic["box"]
  margin=max(graphic["pitches"])
  eligible=[]
  for point in project["survey"]["entries"]:
    if point['sheet']!=sheet or point['mark']!=old[0]:
      continue
    x,y=point["x"],point["y"]
    edge=min(x-l,y-t,r-x,b-y)
    if abs(edge)<=margin:return
    if edge<0:continue
    if (point["bay"]!=bay or point["broken"] or point["quality"]!="multi" or
        "damp-label" in point.get("flag","").split(",") or
        point["dots"] not in ("+","-") or point["pattern"] not in hatches):
      return
    eligible.append(point)
  if len(eligible)<=max(order.index(s) for s in selected):
    return
  cardinal=change[2]
  key="y" if cardinal in ("NORTH","SOUTH") else "x"
  eligible.sort(key=lambda p:p[key],reverse=cardinal in ("SOUTH","EAST"))
  if any(abs(a[key]-b[key])<3 for a,b in zip(eligible,eligible[1:])):
    return
  added=[]
  for rank in selected:
    p=eligible[order.index(rank)]
    code=hatches['dots' if p["dots"]=="+" else p["pattern"]]
    added.append((sheet,bay,code,new[0]))
  evidence=(f"{path}, {issued[0]}, supersedes the cloud on {sheet} revision {issue['number']} "
            f"dated {issue['date']}. In {bay} remove {len(eligible)} ordinary {old[0]} duplex units. "
            f"Allow {len(added)} {new[0]} at the {change[1].lower()} positions from the {cardinal.lower()}. "
            "Keep specialised outlets and other devices. Confirm interpretation of duplex and the lower "
            "cloud edge, projected from the scalloped sides.")
  return [p["id"] for p in eligible],added,evidence,path
