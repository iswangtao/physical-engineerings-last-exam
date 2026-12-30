"""Preserve the last confirmed count through changes to notes and scope."""
from collections import Counter
import device_evidence
import device_takeoff


def prepare(project, counts=None, evidence=None, unresolved=None, *, hatches=None, omit=None,
            fragments=None, single=None, reason=None):
  old = project.get("estimate", {})
  prior = old.get("fields", {})
  fields = dict(counts="", evidence=None, unresolved=None, hatches=None, omit=None,
                fragments=False, single=False)
  fields.update(prior)
  changes = dict(counts=counts, evidence=evidence, unresolved=unresolved,
                 hatches=hatches, omit=omit, fragments=fragments, single=single)
  if all(v is None for v in changes.values()):
    raise ValueError("enter a count or a revision")
  fields.update({k:v for k,v in changes.items() if v is not None})
  if hatches=="":
    if omit is not None or fragments or single or not counts:
      raise ValueError("supply the whole manual census without survey options")
    fields.update(hatches=None, omit=None, fragments=False, single=False)
  elif hatches and prior and prior["hatches"] is None and counts is None:
    raise ValueError("replace the manual count with only the extras when switching to survey")
  if type(fields["fragments"]) is not bool or type(fields["single"]) is not bool:
    raise ValueError("fragments and single require booleans")
  for key,limit in (("evidence",9000),("unresolved",6000)):
    if not fields[key]:
      raise ValueError("provide "+key+" on the initial estimate")
    fields[key] = device_takeoff.text(fields[key],limit)
  manual = Counter(device_takeoff.parse(project,fields["counts"])) if fields["counts"]!="" else Counter()
  plotted = {}
  measured = Counter()
  if fields["hatches"] is not None:
    if fields["omit"] is None:
      fields["omit"] = []
    measured,_ = device_evidence.reviewed(project,fields["hatches"],fields["omit"],
                                           fields["fragments"],fields["single"],plotted)
    fields["omit"] = sorted(fields["omit"])
    if len(plotted)!=sum(measured.values()):
      raise ValueError("check duplicate point IDs")
  views = Counter((sheet,view) for sheet,view,mark in plotted.values())
  before = old.get("points",{})
  lost = sorted({(s,v) for s,v,m in before.values()}-views.keys())
  withdrawn = old.get("manual",Counter())-manual
  incoming = manual-old.get("manual",Counter())
  gained = sorted(plotted.keys()-before.keys())
  removed = sorted(before.keys()-plotted.keys())
  delta = Counter(m for s,v,m in plotted.values())
  delta.subtract(m for s,v,m in before.values())
  for (_,mark,_,_),n in incoming.items():
    delta[mark] += n
  for (_,mark,_,_),n in withdrawn.items():
    delta[mark] -= n
  overlap = measured.keys() & manual.keys()
  if len(overlap)>=4 and sum(min(manual[k],measured[k]) for k in overlap)>=.6*sum(measured.values()):
    raise ValueError("manual count repeats most plotted quantities. Enter extras only or switch to manual mode")
  status = (f"{len(plotted)} plotted positions in {len(views)} views and {sum(manual.values())} "
            f"manual units. Points added {len(gained)}, removed {len(removed)}. "
            "Change by mark " + (", ".join(f"{m} {n:+}" for m,n in sorted(delta.items()) if n) or "none"))
  if overlap:
    status += f". Check {len(overlap)} shared location groups for double counts"
  if lost:
    status += ". Dropped views "+", ".join(f"{s}/{v}" for s,v in lost)
  if withdrawn:
    status += f". Withdrawn manual units {sum(withdrawn.values())}"
  if (lost or withdrawn or removed and (fields["fragments"] is False or fields["single"] is False)) and not reason:
    raise ValueError("estimate unchanged. Supply reason for scope reduction. "+status)
  history = old.get("reasons",())
  if reason is not None:
    why = device_takeoff.text(reason,500)
    if why not in history:
      history = (*history,why)
  args = dict(fields)
  if plotted:
    selected = Counter(plotted.values())
    args["evidence"] += "\n\n### Plot check by view\n\n| Sheet | View | Mark | Quantity |\n|---|---:|---|---:|\n"
    args["evidence"] += "\n".join(f"| {s} | {v} | {m} | {n} |" for (s,v,m),n in sorted(selected.items()))
  if manual:
    args["evidence"] += "\n\n### Entered quantities beyond the plot\n\n" if plotted else "\n\n### Manual count\n\n"
    args["evidence"] += "\n".join("- "+" ".join(k)+f" — {n}" for k,n in sorted(manual.items()))
  if overlap:
    args["evidence"] += "\n\n### Shared locations\n\nVerify that manual allowances cover distinct devices.\n\n"
    args["evidence"] += "\n".join("- "+" ".join(key)+f" — plotted {measured[key]}, manual {manual[key]}"
                                 for key in sorted(overlap))
  if history:
    args["evidence"] += "\n\n### Changes to scope\n\n"+"\n".join("- "+r for r in history)
  if len(args["evidence"])>90000:
    raise ValueError("reduce review text or enter the checked counts manually")
  archive,notes = device_takeoff.compile_estimate(project,**args)
  state = dict(fields=fields, points=plotted, manual=manual, reasons=history)
  return archive,status+"\n"+notes,state
