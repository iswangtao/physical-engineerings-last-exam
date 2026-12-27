"""Survey issued plan views once, retain native anchors and qualify a reviewed count."""
import base64
from collections import Counter,defaultdict
import inspect
import json
import re
import shlex
import zlib

import device_hatches
import device_cloud
import device_dates
import device_doors
import device_equipment
import device_labels
import device_notes
import device_obscured
import device_survey
import workflow


def survey(legend,plans,marks,partition,plant):
  import base64
  import json
  import zlib

  labels = {}
  def read(mask,anchors):
    try:
      labels.update(identify(mask,anchors,marks))
    except (ImportError,AttributeError,ValueError,TypeError,ArithmeticError,IndexError,OSError):
      return
  pages = scan(legend,plans,read)
  layout = {}
  if partition:
    try:
      try:
        key=classify(partition)
      except (ImportError,AttributeError,ValueError,TypeError,ArithmeticError,KeyError,
              IndexError,RuntimeError,OSError):
        key={}
      layout=locate(partition,plans,pages,text_gaps,(key or {}).get("dots"))
      if layout:
        try:
          if key:
            layout["legend"] = key
            notes = {}
            for sheet,path in plans.items():
              result = read_notes(path)
              if result:
                notes[sheet] = result
            if sum(len(str(v)) for v in notes.values())<=12000:
              layout["notes"] = notes
        except (ImportError,AttributeError,ValueError,TypeError,ArithmeticError,KeyError,
                IndexError,RuntimeError,OSError):
          pass
    except (ImportError,AttributeError,ValueError,TypeError,ArithmeticError,KeyError,
            IndexError,RuntimeError,OSError):
      layout={}
  if layout.get("legend"):
    def capture(fn,*args):
      try:
        return fn(*args)
      except (ImportError,AttributeError,ValueError,TypeError,ArithmeticError,KeyError,
              IndexError,RuntimeError,OSError):
        return None
    if plant and layout.get("frame"):
      data=capture(equipment,plant,partition,layout["frame"])
      if data:
        layout["equipment"]=data
    schedule=capture(doors,partition)
    if schedule:
      layout["doors"]=schedule
    changes={}
    for sheet,path in plans.items():
      if "power" in path.lower() and len(pages[sheet].get("views",[]))==1:
        mark=capture(cloud,path)
        if mark and mark.get("tag"):
          dated=capture(revisions,path)
          if dated:
            mark["revisions"]=dated
          changes[sheet]=mark
    if changes:
      layout["clouds"]=changes
  raw = json.dumps([labels,pages,layout],separators=(",",":"),allow_nan=False).encode()
  result=base64.b64encode(zlib.compress(raw,9)).decode()
  if len(raw)>500000 or len(result)>29000:
    raise ValueError("use smaller groups of sheets")
  print(result)


def command(project, locator=None):
  legends=[s for s in project["sheets"].values() if "legend" in s.lower()]
  partitions=[s for s in project["sheets"].values() if "partition" in s.lower()]
  plans=project["plans"]
  if (len(legends)!=1 or not 1<=len(plans)<=12
      or not all(map(workflow._safe_name,legends+partitions+list(plans.values())))):
    return
  functions=[device_survey.scan,device_labels.identify,survey]
  partition=None
  if locator and len(partitions)==1:
    partition=partitions[0]
    functions.extend([locator,device_obscured.text_gaps,device_hatches.classify,device_notes.read_notes,
                      device_equipment.equipment,device_doors.doors,device_cloud.cloud,device_dates.revisions])
  plant=[p for p in project["sheets"].values() if re.search("equipment[ _-]+plan",p,re.I)]
  candidate=plant[0] if len(plant)==1 and workflow._safe_name(plant[0]) else None
  args=legends[0],plans,sorted(project["schedule"]),partition,candidate
  code=("\n".join(map(inspect.getsource,functions))+"\ntry:\n  survey"+repr(args)
        +"\nexcept Exception as e:\n  raise SystemExit(str(e)[:200])")
  cmd="OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -IB -c "+shlex.quote(code)
  if len(cmd.encode())<116000:
    return cmd


def load(project,encoded):
  try:
    raw=zlib.decompressobj()
    expanded=raw.decompress(base64.b64decode(encoded.strip(),validate=True),500001)
    if not raw.eof or len(expanded)>500000:
      raise ValueError("large survey")
    labels,pages,layout=json.loads(expanded)
  except (ValueError,zlib.error) as exc:
    raise ValueError("incomplete plan measurements") from exc
  if set(pages)!=set(project["plans"]):
    raise ValueError("changed plan list")
  mapped={int(k):v["unique"] for k,v in labels.items() if "unique" in v}
  if (len(mapped)!=len(set(mapped.values())) or not set(mapped.values())<=project["schedule"].keys()):
    raise ValueError("unknown or repeated label")
  if set(mapped.values())!=project["schedule"].keys():
    mapped={}
  entries=[]
  for sheet,page in pages.items():
    points=layout.get("sheets",{}).get(sheet,[])
    for index,view in enumerate(page["views"]):
      fit=points[index] if index<len(points) else {}
      positions=fit.get("hits",[])
      full=view["hits"]
      for i,(row,x,y,score) in enumerate(full+view["fragmented"]):
        bay=wall=dots="?"
        flag="unmapped"
        if i<len(positions):
          if positions[i][:3]!=[row,x,y]:
            raise ValueError("coordinate alignment changed")
          bay,wall,dots,flag=positions[i][3:]
        pattern=layout.get("walls",{}).get(wall,[None,"?"])[1]
        entries.append(dict(id=len(entries)+1,sheet=sheet,view=index+1,x=x,y=y,row=row,score=score,
                            mark=mapped.get(row),broken=i>=len(full),bay=bay,wall=wall,pattern=pattern,
                            dots=dots,flag=flag,quality=fit.get("quality","?")))
  if not entries or len(entries)>1000:
    raise ValueError("inspect plans individually")
  return dict(labels=labels,mapped=mapped,pages=pages,layout=layout,entries=entries)


def preview(data):
  labels=data["mapped"]
  notes=["Drawing survey for review. Plan view crops can miss devices and include reference symbols. "
         "Legend row matches are tentative. Counts below exclude keynotes and revisions."]
  if labels:
    notes.append("Printed labels read in legend order " + " ".join(labels[i] for i in sorted(labels)))
    verify=[k for k,rec in data["labels"].items() if rec.get("unique")!=rec["mark"]]
    if verify:
      notes.append("Check ambiguous print on legend rows "+", ".join(verify)+".")
  else:
    notes.append("Unverified labels. Numbers following # indicate one-based legend rows.")
  for sheet,page in data["pages"].items():
    vals=[r for r in data["entries"] if r["sheet"]==sheet]
    counts=Counter((r["mark"] or "#"+str(r["row"]))+("*" if r["broken"] else "") for r in vals)
    notes.append(f"{sheet} ({len(page['views'])} views) "+
                 ", ".join(f"{k} {v}" for k,v in sorted(counts.items())))
  notes.append("* Broken-line shape candidates use neighbourhood support, separate from foreground Dice. "
               "Call inspect_takeoff with a sheet number for point IDs, native positions and review flags.")
  return "\n".join(notes)


def detail(data,sheet):
  sheet=sheet.strip().upper()
  if sheet not in data["pages"]:
    raise ValueError("select one device plan from "+", ".join(data["pages"]))
  page=data["pages"][sheet]
  rows=[sheet+" half-open native pixels from top left. Review only. "
        "Unclassified objects include text and axes. Check against the legend."]
  for n,view in enumerate(page["views"],1):
    rows.append(f"View {n} {view['region']} other components [x,y,w,h] {view['review']}")
  rows.append("ID view legend_row possible_mark x y measure fit bay wall hatch dots tie_points flags")
  for r in data["entries"]:
    if r["sheet"]==sheet:
      rows.append(" ".join(map(str,[r["id"],r["view"],r["row"],r["mark"] or "?",r["x"],r["y"],
        "broken" if r["broken"] else "Dice", r["score"],r["bay"],r["wall"],r["pattern"],
        r["dots"],r["quality"],r["flag"] or "-"])))
  if page.get("error"):
    rows.append(page["error"])
  return "\n".join(rows)


def guide(data,project):
  counts=Counter(r["quality"] for r in data["entries"] if r["bay"]!="?")
  if not counts or not data["mapped"]:
    return ""
  hatches=sorted({p[1] for p in data["layout"]["walls"].values()}-{"?"})
  check=[]
  for r in data["entries"]:
    needs_wall=r["mark"] not in project["enforced"] and r["dots"]!="+"
    if r["bay"]=="?" or needs_wall and "?" in (r["dots"],r["pattern"]):
      check.append(f"ID {r['id']} {r['sheet']} {r['mark']} ({r['x']},{r['y']})")
  summary=""
  if check:
    summary=" Unresolved even with both options, enter manually after checking " + ", ".join(check[:10])
    if len(check)>10:
      summary+=f" and {len(check)-10} more"
    summary+="."
  return ("\nFor a first estimate, write_takeoff can use the surveyed points. Verify legend labels "
          "and partition notes first. Enter a hatches string of space-separated PATTERN=CONDITION "
          "for the observed patterns "+", ".join(hatches+["dots"])+". The dots key confirms the damp hatch. "
          "Mapped points by alignment quality "+str(dict(counts))+". Set single=true only after checking "
          "one-anchor views and fragments=true only after checking broken outlines. Omit obsolete or "
          "duplicate point IDs with omit. With hatches, counts supplies EXTRA allowances and corrections "
          "only. Without hatches, enter the whole census. See inspect_takeoff for IDs."+summary)


def reviewed(project,hatches,omit,fragments,single,points=None):
  data=project.get("survey")
  if not data or not data.get("mapped") or not data["layout"].get("walls"):
    raise ValueError("inspect the drawings and enter the full count without hatches")
  if type(single) is not bool or type(fragments) is not bool:
    raise ValueError("fragments and single require booleans")
  if (not isinstance(omit,list) or not all(type(v) is int and 1<=v<=len(data["entries"]) for v in omit)
      or len(set(omit))!=len(omit)):
    raise ValueError("omit needs distinct point numbers from inspect_takeoff")
  if not isinstance(hatches,str) or not 1<=len(hatches)<=250:
    raise ValueError("enter the observed PATTERN=CONDITION pairs")
  patterns={v[1] for v in data["layout"]["walls"].values()}-{"?"}
  chosen={}
  for term in hatches.split():
    key,_,value=term.partition("=")
    key,value=key.lower(),value.upper()
    if (key not in patterns|{"dots"} or key in chosen or value not in project["walls"]
        or (key=="dots")!=(value=="DAMP")):
      raise ValueError("check wall hatch assignment and dots=DAMP against the manual")
    chosen[key]=value
  if set(chosen)!=(patterns|{"dots"}):
    raise ValueError("supply a mapping for each of "+", ".join(sorted(patterns|{"dots"})))
  measured=Counter()
  skipped=defaultdict(list)
  uncertain=[]
  on_axis=[]
  behind_label=[]
  for r in data["entries"]:
    flag=r["flag"]
    mark=r["mark"]
    code=project["enforced"].get(mark)
    if not code:
      if r["dots"]=="+" or (r["dots"]=="-" and "damp-label" in flag.split(",")):
        code=chosen["dots"]
      elif r["dots"]=="-":
        code=chosen.get(r["pattern"])
    reason=""
    if r["id"] in omit:
      reason="explicit exclusion"
    elif not mark or not code or not re.fullmatch("[A-Z]{1,3}[1-9][0-9]{0,2}",r["bay"]):
      reason="unresolved label, bay or condition"
    elif r["broken"] and not fragments:
      reason="fragmented symbol"
    elif r["quality"] not in ("multi","single") or (r["quality"]=="single" and not single):
      reason="alignment needs review"
    locator=f"{r['sheet']} {r['bay']} ({r['x']},{r['y']})"
    if reason:
      skipped[reason].append(locator)
      continue
    if "axis" in flag.split(","):
      on_axis.append(locator)
    if "damp-label" in flag.split(",") and code==chosen["dots"]:
      behind_label.append(mark+" "+locator)
    if flag or r["quality"]=="single" or r["broken"]:
      uncertain.append(locator)
    measured[r["sheet"],mark,r["bay"],code]+=1
    if points is not None:
      points[r["id"]] = (r["sheet"],r["view"],mark)
  if not measured:
    raise ValueError("no eligible observations in that survey")
  text=["", "### Drawing measurements", "",
        "Printed-legend comparison and registered plan views. Structural bays run in letters east and "
        "numbers north from the south-west corner per criteria §3.2. Positions in parentheses are native "
        "sheet pixels from the upper left for review. Do not use them as construction dimensions.",
        "Condition key — "+", ".join(k+" "+v for k,v in sorted(chosen.items()))+".",
        f"Included {sum(measured.values())} plotted candidates before manual allowances. "
        "Reference and match-line symbols, revision boundaries and nearby shapes require particular care."]
  if on_axis:
    text.append("Provisional west or south bay for symbols within the registration tolerance of a "
                "structural axis. Keep one count per symbol. Review "+", ".join(on_axis)+".")
  if behind_label:
    text.append("Provisional DAMP behind room labels — "+", ".join(behind_label)+
                ". Local dots are obscured. The DAMP label lies between aligned staggered dot rows "
                "inside the same wall faces. Confirm the hatch extent and product listing before order.")
  if uncertain:
    text.append("Check alignment, outlines or boundaries at "+", ".join(uncertain)+".")
  for reason,rows in sorted(skipped.items()):
    text.append(f"Excluded from the plotted count ({reason}) — "+", ".join(rows)+".")
  return measured,"\n\n".join(text)
