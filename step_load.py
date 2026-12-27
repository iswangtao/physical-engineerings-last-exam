"""Solve a staged generator pickup with the issued transient model."""
import functools
import math
import re


def optimise(loads, kw, kva, pf, x, fixed, slope, peak, seconds):
  """Search all admissible first groups, then exact residual subsets.

  At any cut the running load depends only on the loads already transferred.
  Within a minimum number of steps prefer a lower maximum transient dip.
  """
  if not 1<=len(loads)<=14 or any(not math.isfinite(v) or v<=0
      for v in (kw,kva,pf,x,slope,peak,seconds)) or not 0<=fixed<seconds or pf>1:
    raise ValueError("check step-load inputs")
  n = len(loads)
  if any(not 0<r<=s or not math.isfinite(s) for _,r,s,_ in loads):
    raise ValueError("invalid starting or running kVA")
  if len(set(t for t,*_ in loads))!=n:
    raise ValueError("duplicate load")
  full = (1<<n)-1
  first = sum(1<<i for i,(_,_,_,life) in enumerate(loads) if life)
  running,starting = [0.0]*(full+1),[0.0]*(full+1)
  for mask in range(1,full+1):
    bit = mask & -mask
    _,r,s,_ = loads[bit.bit_length()-1]
    running[mask],starting[mask] = running[mask-bit]+r,starting[mask-bit]+s
  if running[full]*pf>kw+1e-9:
    raise ValueError("running kW exceeds standby capacity")

  def transient(mask,step):
    return 100*x*starting[step]/(kva+x*(starting[step]+running[full^mask]))

  @functools.lru_cache(None)
  def best(mask):
    if not mask:
      return 0,0,()
    force = first if mask==full else 0
    free = mask^force
    sub = free
    choice = None
    while True:
      pick = sub|force
      if not pick:
        break
      dip = transient(mask,pick)
      if dip<=peak and fixed+slope*dip<=seconds:
        suffix = best(mask^pick)
        if suffix is not None:
          cand = (1+suffix[0],max(dip,suffix[1]),(pick,)+suffix[2])
          if choice is None or cand<choice:
            choice = cand
          if pick==mask:
            break
      if not sub:
        break
      sub = (sub-1)&free
    return choice

  result = best(full)
  if not result:
    raise ValueError("no feasible transfer sequence")
  sequence = []
  left = full
  for i,mask in enumerate(result[2],1):
    dip = transient(left,mask)
    tags = ", ".join(v[0] for j,v in enumerate(loads) if mask&(1<<j))
    sequence.append([i,tags,round(starting[mask],6),round(dip,7),round(fixed+slope*dip,7),
                     round(running[full^left],6)])
    left ^= mask
  return sequence


def study(files, pdfs, tables):
  def single(items):
    values = list(items)
    if len(values)!=1:
      raise ValueError("need one active source for each generator parameter")
    return values[0]

  def source(pattern):
    return single((p.rsplit("/",1)[-1]," ".join(s.split()))
                  for p,s in pdfs.items() if re.search(pattern,p,re.I))

  def param(text,pattern):
    return float(single(re.findall(pattern,text,re.I)))

  data,gen = source(r"generator[_ -]data[_ -]sheet")
  standard,limits = source(r"installation[_ -]electrical")
  method,basis = source(r"generator[_ -]step[_ -]load")
  if not all(s in basis for s in ("100 x Xd2 x kVA(step) / ( kVA(alternator) + Xd2 x ( kVA(step) + kVA(running) ) )",
      "must be carried by the first step","scheduled locked-rotor kVA")):
    raise ValueError("review transient method")
  kw,kva = map(float,single(re.findall(r"Rating, standby ([\d.]+) kW / ([\d.]+) kVA",gen)))
  pf = param(gen,r"Rated power factor ([\d.]+)")
  x = param(gen,r"Subtransient reactance .{1,80}? ([\d.]+) per unit")
  fixed,slope = map(float,single(re.findall(r"t\(recovery, seconds\) = ([\d.]+) \+ ([\d.]+) x dip",basis)))
  peak = param(limits,r"transient voltage dip must not exceed ([\d.]+) percent")
  sec = param(limits,r"recover to within [\d.]+ percent of rated voltage within ([\d.]+) seconds")
  clause = single(re.findall(r"(\d+\.\d+) Generator performance class",limits))
  schedule,tab,rows = single((p.rsplit("/",1)[-1],n,r) for p,t in tables.items()
      for n,r in t.items() if r and r[0][:6]==["load tag","description","transfer switch",
          "NFPA 70 article","running kVA","starting (locked-rotor) kVA"])
  loads = []
  for tag,_,switch,article,run,start,*_ in rows[1:]:
    if (not isinstance(tag,str) or not switch or not re.match(r"70[02]\b",str(article))
        or not all(re.fullmatch(r"\d+(?:\.\d+)?",str(v)) for v in (run,start))):
      raise ValueError("check transfer loads")
    loads.append((tag,float(run),float(start),str(article).startswith("700")))
  seq = optimise(loads,kw,kva,pf,x,fixed,slope,peak,sec)
  sections = "ENGINE-GENERATOR SET"
  reg = [[data,"Rating, standby","Standby duty",f"{kw:g} kW / {kva:g} kVA",sections],
         [data,"Subtransient reactance","Alternator reactance",f"{x:g} pu",sections],
         [method,"3","Step dip model","100 Xd2 S / (kVA + Xd2 (S + R))",sections],
         [method,"4","Recovery time",f"{fixed:g} + {slope:g} x dip percent, seconds",sections],
         [method,"5","Complete pickup, emergency loads on first step",f"{len(seq)} steps",sections],
         [schedule,tab,"Transfer each scheduled load once",f"{len(loads)} loads",sections],
         [standard,clause,"Maximum transient dip and recovery",f"{peak:g} percent, {sec:g} seconds",sections]]
  notes = [f"Provide {kw:g} kW, {kva:g} kVA standby service at power factor {pf:g}. "
           f"Limit transient voltage dip to {peak:g} percent and recovery to {sec:g} seconds.",
           "Apply the following pickup sequence. Allow recovery between steps."]
  notes.extend(f"Step {i}. Transfer {tags} ({s:g} starting kVA, {r:g} running kVA already carried). "
               f"Calculated dip {dip:.3f} percent. Recovery {delay:.3f} seconds."
               for i,tags,s,dip,delay,r in seq)
  return {"StepLoad":seq,"Register":reg,"generator":notes}
