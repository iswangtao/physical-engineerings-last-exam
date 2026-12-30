"""Discrete cable sizing on radial networks with shared banks and tray loads."""
import csv
import io
import math
import re


def check(ok,why):
  if not ok:
    raise ValueError("conductor design: "+why)


def single(items):
  item, = items
  return item


def catalog(files,pdfs,tables):
  text = single(s for p,s in pdfs.items() if "/vendor/" in p and "Reference raceway trade size" in s)
  sheet = single(raw for p,raw in files.items() if "/vendor/" in p and p.endswith(".csv"))
  costs = {}
  for row in csv.reader(io.StringIO(sheet.decode('utf-8-sig'))):
    if not row or row[0].startswith("#") or row[0]=="size":
      continue
    check(len(row)==11 and row[0] not in costs,"unit prices")
    costs[row[0]] = [tuple(map(float,row[i:i+2])) for i in (2,5,8)]
    check(all(abs(sum(pair)-float(row[i]))<0.002 for pair,i in zip(costs[row[0]],(4,7,10))),"rate total")
  sizes = list(costs)
  wire = {"CU":{},"AL":{}}
  material = None
  ref = {}
  race = {}
  for line in text.splitlines():
    s = " ".join(line.split()).replace(" kcmil","_kcmil")
    if re.match(r"4\.2 Copper",s):
      material = "CU"
    if re.match(r"4\.3 Alumini?um",s):
      material = "AL"
    if s.startswith("4.4 Reference"):
      material = "ref"
    if s.startswith("4.5 "):
      material = None
    if s.startswith("4.6.1 Rigid"):
      material = "trade"
    if s.startswith("4.7 "):
      break
    cells = [a.replace("_kcmil"," kcmil") for a in s.split()]
    if not cells:continue
    if material in wire and cells[0] in costs and len(cells)==12:
      size = cells[0]
      area,od,r,pvc,steel,*amps = map(float,cells[1:])
      check(size not in wire[material] and min(area,od,r,pvc,steel,*amps)>0,"cable data")
      wire[material][size] = dict(cmil=area,od=od,r=r,pvc=pvc,steel=steel,
                                   pipe=amps[:3],tray=amps[3:])
    if material=="ref" and cells[0] in costs and len(cells) in (2,4):
      for size,value in zip(cells[::2],cells[1::2]):
        ref[size] = float(value)
    if material=="trade" and len(cells) in (3,6) and cells[0][0].isdigit():
      for i in range(0,len(cells),3):
        trade,inner,area = map(float,cells[i:i+3])
        race[trade] = inner,area
  prices = {}
  for item,unit,m,l,total in tables["Unit prices"][1:]:
    if match:=re.search(r"steel conduit, ([.0-9]+) inch",item):
      check(unit=="per foot" and abs(m+l-total)<1e-5,"conduit price")
      prices[float(match[1])] = m,l
  check(set(prices)==set(race) and set(ref.values())<=set(race),"trade sizes")
  check(sizes and list(wire['CU'])==list(wire['AL'])==list(ref)==sizes,"vendor series")
  area = {s:wire["CU"][s]["cmil"] for s in sizes}
  check(list(area.values())==sorted(set(area.values())),"sizes out of order")
  alpha = re.search(r"a = ([.0-9]+) per kelvin for copper and ([.0-9]+) per kelvin for aluminium"," ".join(text.split()))
  check(alpha,"temperature coefficients")
  return dict(sizes=sizes,area=area,race=race,prices=prices,wire=wire,costs=costs,ref=ref,
              alpha=dict(zip(("CU","AL"),map(float,alpha.groups()))))


def ground(ocpd):
  # NFPA 70 (2023), Table 250.122, copper, supported portion of the range.
  check(15<=ocpd<=2000,"check grounding range")
  return next(size for end,size in zip((20,60,100,200,300,400,500,600,800,1000,1200,1600,2000),
       "12 10 8 6 4 3 2 1 1/0 2/0 3/0 4/0 250".split()) if ocpd<=end).replace("250","250 kcmil")


def circuits(tables,geo,basis,book):
  params,r,z = (basis[k] for k in ("params","rules","zones"))
  equipment = {a[0]:a for a in tables["Equipment"][1:]}
  motors = {a[1]:a for a in tables["Motors and packaged equipment"][1:]}
  result = {}
  for row in tables["Connected loads"][1:]:
    code,title,src,dst,kind,v,ph,ocpd,load,pf,install,sheet,continuous = row
    service = kind=="Service entrance"
    generic = kind=="Feeder"
    xf = kind.startswith("Transformer ")
    branch = not (service or generic or xf)
    fire = kind=="Fire pump feeder"
    bank = geo['routes'][code].get('bank')
    tray = "tray" in install.lower()
    ccc = 2 if ph==1 else 3
    check(code not in result and ph in (1,3) and 0<pf<=1 and min(v,load,ocpd)>0,"load schedule")
    check(bool(bank)+tray+("Raceway" in install)==1,"installation")
    check((src in equipment and dst in equipment) and (not branch or code in motors or
          kind.endswith("branch circuit")),"circuit endpoints or class "+code)
    devices = [equipment[src],equipment[dst]]
    term = min(r['term_low'] if ocpd<=r['term_break_a'] else r['term_high'],*(a[4] for a in devices))
    maximum = min(book['area'][a[5]] for a in devices)
    sets = min(r['max_sets'],*(a[6] for a in devices))
    if code in motors:
      check(abs(motors[code][4]-load)<0.02,"motor load discrepancy")
    design = load*r['continuous_pct']/100
    vd = load
    if service:
      design,vd = equipment[dst][2],ocpd
    elif generic:
      design,vd = max(ocpd,design if continuous=="yes" else load),ocpd
    elif kind.endswith("branch circuit"):
      design = ocpd
      if kind.startswith("Receptacle"):
        vd = ocpd*r["receptacle_pct"]/100
    elif kind.startswith("Transformer primary"):
      vd = load*(1+r["xfr_loss_pct"]/100)
    ambient = z['mechanical'] if fire or src in z['hot_tags'] or dst in z['hot_tags'] else z['ceiling']
    if bank:ambient = params['earth_ambient_c']
    elif tray:ambient = params['roof_ambient_c']
    else:ambient = max(z['floor'],ambient)
    result[code] = dict(code=code,title=title,src=src,dst=dst,v=v,ph=ph,pf=pf,service=service,branch=branch,
           bank=bank,tray=tray,klass=install,design=design,load=load,ocpd=ocpd,vd=vd,ambient=ambient,
           ccc=ccc,maximum=maximum,limit=int(sets),term=term,locked=motors[code][5] if fire else None,
           length=geo["lengths"][code])
  return result


def tray_rating(c,w,mat,n,r,params,book):
  temp = r['tc']
  a = book['alpha'][mat]
  resistance = w['r']/304.8*(1+a*(temp-20))/(1+a*(r['r_temp_c']-20))
  outside = w['od']*.0254
  thermal = 1/(math.pi*outside*r['h'])
  solar = r['alpha']*params['solar_irradiance_w_m2']*outside*thermal
  return math.sqrt(max(0,temp-c['ambient']-solar)/
                   (resistance*thermal*(1+r['tray_factor']*(n-r['ccc_base']))))


def candidate_rows(c,book,basis,solve,occupancy):
  r,p = basis["rules"],basis["params"]
  a,wire = book["area"],book["wire"]
  bank,tray = c["bank"],c["tray"]
  code,ccc = c["code"],c["ccc"]
  count = ccc
  base = ground(c['ocpd'])
  leg = c["length"]
  rows = []
  for mat in wire:
    for sets in range(1,c["limit"]+1):
      required = c["design"]/sets
      floor = max(a[r['feeder_min']],a[r['aluminum_min']] if mat=='AL' else 0,
                  a[r['parallel_min']] if sets>1 else 0)
      baseline = None
      for size in book['sizes']:
        if not floor<=a[size]<=c['maximum']:continue
        w = wire[mat][size]
        ratings = w["tray" if tray else "pipe"]
        term = ratings[[60,75,90].index(c["term"])]
        if term<required:continue
        rating = term
        raw = dict(sets=sets,load=c['load'],design=c['design'],od=w['od'],cmil=w['cmil'],ccc=ccc,
                   wires=count,r=w['r'],material=mat,egc_od=wire['CU'][base]['od'])
        if bank:
          pass
        elif tray:
          rating = min(term,tray_rating(c,w,mat,occupancy,r,p,book))
        else:
          ambient = math.sqrt((r['tc']-c['ambient'])/(r['tc']-r['ambient_base_c']))
          grouping = min(1,math.sqrt(r["ccc_base"]/ccc))
          rating = min(term,ratings[-1]*ambient*grouping)
        if rating<required:continue
        if baseline is None:baseline = size
        minimum = a[base]*a[size]/a[baseline]
        egc = next((s for s in a if a[s]+1e-6>=minimum),None)
        if egc is None:continue
        raw["egc_od"] = wire["CU"][egc]["od"]
        if bank and not solve.partial({code:raw}):
          continue
        trade = None
        if not (tray or bank):
          for diameter,(inside,area) in sorted(book['race'].items()):
            if diameter<book["ref"][size]:continue
            ratio = inside/w['od']
            if count+1==3 and r['jam_low']<=ratio<=r['jam_high']:continue
            used = math.pi/4*(count*w['od']**2+raw["egc_od"]**2)
            if used<=area*r["fill_pct"]/100:
              trade = diameter
              break
          if trade is None:continue
        x = w['pvc'] if bank or tray else w['steel']
        k = math.sqrt(3) if c['ph']==3 else 2
        pf = c["pf"]
        drop = k*c["vd"]*(leg/1000)*(w['r']*pf+x*math.sqrt(1-pf*pf))/sets
        percent = 100*drop/c['v']
        local = p["vd_limit_branch_pct" if c['branch'] else "vd_limit_feeder_pct"]
        if percent>(r["fire_run_pct"] if c['locked'] else local):continue
        cost = book['costs'][size]
        phases = cost[mat=='AL']
        ground_cost = book['costs'][egc][0]
        unit = book['prices'][trade] if trade else (0,0)
        bills = ((sets*leg*(count+1),tuple(sets*leg*(count*x+y) for x,y in zip(phases,ground_cost))),
                 (sets*2,tuple(sets*2*x for x in cost[2])),
                 (sets*leg if trade else 0,tuple(sets*leg*x for x in unit)))
        row = dict(raw,code=code,size=size,egc=egc,trade=trade,amp=rating,x=x,drop=drop,vd_pct=percent,
                   base=baseline,term=term,occupancy=occupancy,bills=bills,large=a[size]>a[r["large_above"]],
                   width=sets*(count*w['od']+raw['egc_od']) if tray else 0,
                   price=sum(sum(pair) for qty,pair in bills))
        rows.append(row)
  return rows


def feeders(cs):
  paths = {}
  for key,c in cs.items():
    parent = c
    chain = []
    while not parent["service"]:
      parent = single(f for f in cs.values() if f["dst"]==parent["src"])
      check(parent['code'] not in chain and not parent["branch"],"radial feeder path")
      chain.append(parent['code'])
    paths[key] = chain
  return paths


def design(cs,basis,geo,book,solver):
  import warnings
  import time
  from scipy.optimize import Bounds,LinearConstraint,milp
  from scipy.sparse import csr_matrix
  import numpy as np
  started = time.monotonic()
  r,p = basis["rules"],basis["params"]
  paths = feeders(cs)
  trays = [c for c in cs.values() if c['tray']]
  check(len({c["klass"] for c in trays})<=1,"separate trays")
  occupancy = {0}
  for c in trays:
    occupancy = {n+c["ccc"]*i for n in occupancy for i in range(1,c["limit"]+1)}
  check(len(occupancy)<=12 and not basis['transformer_reset'],"shared drop and tray model")
  opts = []
  for key,c in cs.items():
    for n in (sorted(occupancy) if c['tray'] else [0]):
      opts.extend(candidate_rows(c,book,basis,solver,n))
    check(opts and opts[-1]['code']==key,"no cable candidates for "+key)
  check(len(opts)<3500,"schedule too large")
  large = sorted({o['size'] for o in opts if o['large']})
  use = {s:len(opts)+i for i,s in enumerate(large)}
  take = {n:len(opts)+len(use)+i for i,n in enumerate(sorted(occupancy))}
  m = len(opts)+len(use)+len(take)
  rows,low,high = [],[],[]
  def constrain(terms,lo=-np.inf,hi=np.inf):
    row = np.zeros(m)
    for i,value in terms:row[i]+=value
    rows.append(row)
    low.append(lo)
    high.append(hi)
  for k,c in cs.items():
    own = [i for i,o in enumerate(opts) if o["code"]==k]
    constrain(((i,1) for i in own),1,1)
    if c['tray']:
      for n,y in take.items():
        constrain([(i,1) for i in own if opts[i]['occupancy']==n]+[(y,-1)],0,0)
    for s in {opts[i]['size'] for i in own}&set(use):
      constrain([(i,1) for i in own if opts[i]['size']==s]+[(use[s],-1)],hi=0)
    upstream = [(i,o['vd_pct']) for i,o in enumerate(opts) if o['code'] in paths[k]]
    local = [(i,opts[i]['vd_pct']) for i in own]
    if c['locked']:
      constrain(upstream+local,hi=r['fire_run_pct'])
      constrain(upstream+[(i,v*c['locked']/c['vd']) for i,v in local],hi=r['fire_start_pct'])
    else:
      constrain(upstream+local,hi=p['vd_limit_total_pct' if c['branch'] else 'vd_limit_feeder_pct'])
  constrain(((i,1) for i in use.values()),hi=r['max_sizes'])
  constrain(((i,1) for i in take.values()),1,1)
  constrain([(i,o['sets']*o['ccc']) for i,o in enumerate(opts) if cs[o['code']]['tray']]+
            [(y,-n) for n,y in take.items()],0,0)
  constrain(((i,o['width']) for i,o in enumerate(opts)),hi=r['tray_width_in']*r['tray_fill_pct']/100)
  for bank in geo['banks'].values():
    constrain(((i,o['sets']) for i,o in enumerate(opts) if o['code'] in bank['circuits']),hi=len(bank['available']))
  # The two price regimes share the same physical restrictions and thermal cuts.
  lengths = np.array([o['bills'][0][0] for o in opts]+[0]*(m-len(opts)))
  results = []
  failures = 0
  for discount in (True,False):
    fraction = r['discount_pct']/100 if discount else 0
    obj = np.array([o['price']-fraction*sum(o['bills'][0][1]) for o in opts]+[0.]*(m-len(opts)))
    minimum,maximum = (r['discount_ft'],np.inf) if discount else (-np.inf,r['discount_ft']-1)
    for step in range(36):
      budget = 24-(time.monotonic()-started)
      check(budget>0,"search time")
      matrix = csr_matrix(rows+[lengths])
      with warnings.catch_warnings():
        warnings.filterwarnings("ignore",message="Unrecognized options detected.*")
        result = milp(obj,integrality=1,bounds=Bounds(0,1),
                      constraints=LinearConstraint(matrix,low+[minimum],high+[maximum]),
                      options=dict(threads=1,time_limit=min(6,budget),mip_rel_gap=1e-7))
      if result.status==2:break
      check(result.success and np.allclose(result.x,np.rint(result.x),atol=1e-5),"integer cable selection")
      keep = [i for i in range(len(opts)) if result.x[i]>.5]
      flags = np.rint(result.x)
      check(min(matrix@flags-(low+[minimum]))>=-1e-6 and
            min((high+[maximum])-matrix@flags)>=-1e-6,"check dispatch")
      chosen = {opts[i]['code']:opts[i].copy() for i in keep}
      check(chosen.keys()==cs.keys(),"selection coverage")
      underground = {k:o for k,o in chosen.items() if cs[k]['bank']}
      outcome = solver(underground)
      if outcome is None:
        bad = []
        for bank in geo['banks'].values():
          ids = [i for i in keep if opts[i]['code'] in bank['circuits']]
          if ids and solver.partial({opts[i]['code']:opts[i] for i in ids}) is None:
            constrain([(i,1) for i in ids],hi=len(ids)-1)
            bad.append(ids)
        check(bad,"inconsistent thermal solution")
        failures += 1
        continue
      for k,o in chosen.items():
        if k in outcome:
          o.update(ducts=outcome[k]['ducts'],rise=outcome[k]['rise'],amp=min(o['term'],outcome[k]['amp']),
                   thermal=outcome[k]['amp'],alt_amp=outcome[k]['alt_amp'])
        check(o['amp']*o['sets']+1e-6>=cs[k]['design'],"ampacity and termination")
        o['total_vd'] = o['vd_pct']+sum(chosen[j]['vd_pct'] for j in paths[k])
      results.append((float(result.fun),fraction,chosen))
      break
    else:
      raise ValueError("review duct allocation")
  check(results,"no feasible cable design")
  cost,fraction,chosen = min(results,key=lambda row:row[0])
  return dict(selection=chosen,paths=paths,cost=cost,discount=fraction,candidates=len(opts),
              regimes=[(row[1],row[0]) for row in results],thermal_cuts=failures)
