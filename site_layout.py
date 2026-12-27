"""Search a single loaded access road on a rectangular campus.

Use metre coordinates. Keep structures and the entire road width clear of
buffered exclusion envelopes. Extend utilities and road arms by phase.
"""
import itertools
import json
import math


def center(box):
  x, y, u, v = box
  return ((x+u)/2, (y+v)/2)


def area(box):
  x, y, u, v = box
  return (u-x)*(v-y)


def separated(a,b,margin=0.):
  return (a[0] > b[2]+margin or b[0] > a[2]+margin or
          a[1] > b[3]+margin or b[1] > a[3]+margin)


def intercept(a, b, box, height):
  # Clip a sight line to the occupied prism, discounting grazing contact.
  enter, leave = .00001, .99999
  for i, (low,high) in enumerate([(box[0],box[2]),(box[1],box[3]),(0.,height)]):
    low += .10
    high -= .10
    if high <= low:
      return False
    delta = b[i]-a[i]
    if abs(delta)<1e-10:
      if not low <= a[i] <= high:
        return False
      continue
    t0,t1 = (low-a[i])/delta,(high-a[i])/delta
    enter = max(enter,min(t0,t1))
    leave = min(leave,max(t0,t1))
    if enter >= leave:
      return False
  return True


def environmental(layout, specs, receptors, rules, phase):
  active = {k:v for k,v in layout.items() if specs[k]["phase"]<=phase and v[1]>0}
  levels = []
  for p in receptors:
    intensity = 0.
    for k,(box,h,_) in active.items():
      def blocked(start_z, finish_z):
        start, end = (*p,start_z), (*center(box),finish_z)
        return any(j!=k and intercept(start,end,other,top)
                   for j,(other,top,_) in active.items())
      if specs[k]["use"]=="generator_yard":
        # A single convex blocker must cover the full roof as seen from this eye.
        eye = (*p,rules["eye_m"])
        x,y,u,v = box
        roof = [(a,b,max(h,rules["source_min"])) for a in (x,u) for b in (y,v)]
        if not any(j!=k and all(intercept(eye,pt,other,top) for pt in roof)
                   for j,(other,top,_) in active.items()):
          return None
      power = specs[k]["sound"]
      if not power:
        continue
      source = max(h, rules["source_min"])
      receiver = rules["receiver_m"]
      distance = math.dist((*center(box),source),(*p,receiver))
      if distance < .01:
        return None
      loss = rules["insertion_db"] if blocked(receiver,source) else 0.
      intensity += 10**((power - 20*math.log10(distance) - 11 - loss)/10)
    levels.append(10*math.log10(max(intensity,1e-20)))
  return levels


def corridors(bounds, zones, radius):
  # Rectangular envelopes leave a set of safe entrance intervals.
  left,_,right,_ = bounds
  gaps = []
  start = left+radius+1
  for x,_,u,_ in sorted(zones):
    if x-radius-1 > start:
      gaps.append((start,min(x-radius-1,right-radius-1)))
    start = max(start,u+radius+1)
  gaps.append((start,right-radius-1))
  return [(x+u)/2 for x,u in gaps if u>=x]


def _shape(item, depth, factor, rules):
  base = item["area"]*1.005
  story = rules["floor_height_m"]
  aspect = item["aspect"]
  if item["gfa"]:
    levels = max(1,math.ceil(item["gfa"]/base))
    h = story*levels
    factor = 1.
  else:
    levels = 0
    h = min(rules["height_m"], 3. if item["use"]=="generator_yard" else 5.)
  if h>rules["height_m"] or levels>200:
    return None
  along = min(depth,math.sqrt(base)*factor,math.sqrt(base*aspect))
  if along<=0:
    return None
  width = math.ceil(100*base/along)/100
  if max(width/along,along/width)>aspect+1e-8:
    return None
  return width,along,h,levels


def _retention(site, required, gate, road_y, radius):
  left,bottom,right,_ = site["bounds"]
  limit = road_y-radius-1.
  for aspect in (1.,1.5,.67,2.,.5):
    w = math.sqrt(required*aspect)
    h = required/w
    for x in (left+1, right-1-w, gate-radius-w-2,gate+radius+2):
      for y in (bottom+1,bottom+1+h/2):
        box = (x,y,x+w,y+h)
        if (x<left or x+w>right or y+h>=limit or
            not (x+w < gate-radius or x > gate+radius)):
          continue
        if all(separated(box,zone) for zone in site["zones"]):
          return box
  return None


def _screen(site, layout, name, generator, gate, road_y, radius, pond):
  """Place a strip of earth between the access road and exposed receivers."""
  area_m2 = site["specs"][name]["area"]*1.05
  left,bottom,right,_ = site["bounds"]
  limit = road_y-radius-1.
  gen = center(layout[generator][0])
  for ratio in (4.,2.,1.,.5):
    w = math.sqrt(area_m2*ratio)
    h = area_m2/w
    if limit-h<=bottom or w>=right-left-2:
      continue
    xs = []
    for x,y in site["receptors"]:
      if y < limit-h:
        xs.append(x+(gen[0]-x)*(limit-.5*h-y)/(gen[1]-y))
    xs += [gen[0], right-w/2-1, left+w/2+1]
    for x in xs:
      lo = min(right-w-1,max(left+1,x-w/2))
      box = (lo,limit-h,lo+w,limit)
      if (not (box[2]<gate-radius-1 or box[0]>gate+radius+1)
          or not separated(box,pond,1.) or any(not separated(box,z) for z in site["zones"])):
        continue
      yield box


def _networks(site, layout, gate, road_y, front, sub):
  specs, rules = site["specs"],site["limits"]
  lane = rules["road_width_m"]
  lines, edges = [], []
  segment = rules["segment_m"]
  def line(kind, phase, points, link=None):
    if any(math.dist(a,b)<segment for a,b in zip(points,points[1:])):
      raise ValueError("network segment below minimum")
    code = ("R" if kind=="road" else "M")+str(len(lines)+1)
    lines.append(dict(id=code,type=kind,phase=phase,geom=points,width_m=lane if kind=="road" else 0.))
    if link:
      a,b,role = link
      edges.append(dict(u=a,v=b,type=role,via=code))

  line("road",1,[(gate,site["bounds"][1]),(gate,road_y)])
  lo = hi = gate
  for phase in (1,2):
    boxes = [box for k,(box,h,_) in layout.items() if specs[k]["phase"]==phase]
    if boxes:
      x = min(b[2]-min(lane,(b[2]-b[0])/2) for b in boxes)
      u = max(b[0]+min(lane,(b[2]-b[0])/2) for b in boxes)
      if x < lo:
        reach = min(x,lo-segment)
        line("road",phase,[(lo,road_y),(reach,road_y)])
        lo = reach
      if u > hi:
        reach = max(u,hi+segment)
        line("road",phase,[(hi,road_y),(reach,road_y)])
        hi = reach
  offset = min(1.,rules["connection_m"]/2)
  bus = (center(layout[sub][0])[0], front-offset)
  entry = site["feed"]
  if entry[1]>=front:
    return None
  line("mv_power",1,[entry,bus],("GRID",sub,"utility_feed"))
  for k in layout:
    if specs[k]["use"]=="data_hall":
      # Terminate each branch in the nearer half of the accessible facade.
      x,_,u,_ = layout[k][0]
      connection = .25*x+.75*u if u<bus[0] else .75*x+.25*u
      end = (connection,front-offset)
      line("mv_power",specs[k]["phase"],[bus,end],(sub,k,"power_feed"))
  return {"networks":lines,"graph":{"nodes":[*specs,"GRID"],"edges":edges}}


def _lengths(payload, phase):
  road, power = 0.,0.
  for line in payload["networks"]:
    if line["phase"]<=phase:
      points = line["geom"]
      length = math.fsum(math.dist(a,b) for a,b in zip(points,points[1:]))
      if line["type"]=="road":
        road += length
      else:
        power += length
  return road,power


def _options(site, shapes, front, sub, gen):
  left,_,right,_ = site["bounds"]
  r = site["limits"]
  lo, hi = left+r["setback_m"]+.5, right-r["setback_m"]-.5
  for order in itertools.permutations(sorted(shapes)):
    # For two halls give each a separate feed on its own side of the bus.
    halls = [k for k in order if site["specs"][k]["use"]=="data_hall"]
    if len(halls)==2 and not order.index(halls[0]) < order.index(sub) < order.index(halls[1]):
      continue
    widths = []
    for j,k in enumerate(order):
      gap = (0 if not j else r["hazard_m"]+1 if gen in (k,order[j-1]) else 3.)
      widths.append((gap,shapes[k][0]))
    spare = hi-lo-math.fsum(g+w for g,w in widths)
    if spare < 0:
      continue
    for fraction in (0.,.5,1.):
      layout = {}
      x = lo+fraction*spare
      for k,(gap,width) in zip(order,widths):
        x += gap
        _,depth,height,levels = shapes[k]
        layout[k] = ((x,front,x+width,front+depth),height,levels)
        x += width
      # Step the yard back behind its neighbour, keeping apparatus access.
      (x,y,u,v),height,levels = layout[gen]
      room = min(site["bounds"][3]-r["setback_m"]-.5-v,
                 r["access_m"]-r["road_width_m"]/2-3.5)
      for fraction_back in ((1.,.66,.33,0.) if room>0 else (0.,)):
        dy = room*fraction_back
        layout[gen] = ((x,y+dy,u,v+dy),height,levels)
        yield dict(layout)


def plan(site):
  """Rank complete layouts. Cost never compensates for a failed constraint."""
  r = site["limits"]
  specs = site["specs"]
  left,bottom,right,top = site["bounds"]
  roles = {v["use"]:k for k,v in specs.items()}
  sub, gen = roles["substation"], roles["generator_yard"]
  pond, berm = roles["stormwater_retention"],roles["berm"]
  occupied = sorted(set(specs)-{pond,berm})
  radius = r["road_width_m"]/2
  if r["access_m"] <= radius+1.:
    raise ValueError("road width leaves insufficient clearance")
  front_gap = min(3., (r["access_m"]-radius)*.75)
  if r["connection_m"]<.1 or front_gap < 1.:
    raise ValueError("inspect access and service offsets")
  gaps = corridors(site["bounds"],site["zones"],radius)
  gaps = sorted(gaps,key=lambda x:abs(x-(left+right)*.5))[:4]
  limit = top-r["setback_m"]-.5
  lower = max([bottom]+[z[3] for z in site["zones"]])+radius+1
  lower = max(lower,site["feed"][1]-front_gap-radius+1.5)
  upper = limit-max(math.sqrt(specs[k]["area"]/specs[k]["aspect"]) for k in occupied)-radius-front_gap
  best = None
  count = 0
  for gate,step,factor in itertools.product(gaps,(0.,.2,.4,.6,.8),(1.,1.25,1.5)):
    if upper < lower:
      break
    road_y = lower+(upper-lower)*step
    front = road_y+radius+front_gap
    shapes = {k:_shape(specs[k],limit-front,factor,r) for k in occupied}
    if not all(shapes.values()):
      continue
    built = math.fsum(s[0]*s[1] for s in shapes.values())
    coverage = 100*built/area(site["bounds"])
    if coverage>r["coverage_pct"]:
      continue
    for layout in _options(site,shapes,front,sub,gen):
      count += 1
      if count > 18000:
        break
      try:
        payload = _networks(site,layout,gate,road_y,front,sub)
      except ValueError:
        continue
      if not payload:
        continue
      metrics = {}
      valid = True
      for phase in (1,2):
        road,power = _lengths(payload,phase)
        cost = (road*r["road_cost"]+power*r["cable_cost"] if phase==1
                else road*.3+power)
        cap = r["phase_cap" if phase==1 else "total_cap"]
        root = center(layout[sub][0])
        lower_bound = max([math.dist(root,site["feed"])]+[
            math.dist(root,center(layout[k][0])) for k in occupied
            if specs[k]["use"]=="data_hall" and specs[k]["phase"]<=phase])
        if cost>cap or power<lower_bound+.01:
          valid = False
          break
        metrics[phase] = dict(road_m=road,power_m=power,cost=cost,cap=cap)
      if not valid:
        continue
      price = (road*site["weights"][0]+power*site["weights"][1],metrics[1]["cost"])
      if best and best[0]<=price:
        continue
      # Allow for junctions, end caps and rounding in paved area.
      paved = road*2*radius+len(payload["networks"])*(2*radius)**2
      reserve = max(specs[pond]["area"],(built+paved)*r["retention_pct"]/100)*1.05
      basin = _retention(site,reserve,gate,road_y,radius)
      if basin is None:
        continue
      layout[pond] = (basin,0.,0)
      for strip in _screen(site,layout,berm,gen,gate,road_y,radius,basin):
        layout[berm] = (strip,r["berm_height_m"],0)
        levels = {p:environmental(layout,specs,site["receptors"],r,p) for p in (1,2)}
        if any(a is None or any(v>r["noise_db"]-.05 for v in a) for a in levels.values()):
          continue
        detail = dict(coverage_pct=coverage,pond_m2=area(basin),gate_x=gate,
                      phases={p:dict(metrics[p],noise_db=levels[p]) for p in levels})
        best = (price,dict(layout),payload,detail)
        break
  if not best:
    raise ValueError(f"no supported layout after {min(count,18000)} placement trials")
  _,layout,payload,summary = best
  summary["candidates"] = min(count,18000)
  return layout,payload,summary


def model(site, layout, payload):
  items = []
  for name,(box,top,levels) in sorted(layout.items()):
    x,y,u,v = box
    base = -.35 if top==0 else 0.
    spec = site["specs"][name]
    footprint = [[x,y],[u,y],[u,v],[x,v]]
    props = dict(LayoutId=name, LayoutType=spec["use"], Phase=spec["phase"], HeightM=float(top),
                 GrossFloorAreaM2=float(area(box)*max(1,levels)))
    items.append(dict(name=name,footprint=footprint,base=base,height=top-base,
                      storeys=[top*i/levels for i in range(levels)],psets={"DCD_Layout":props}))
  network = json.dumps(payload,separators=(",",":"),allow_nan=False,ensure_ascii=False)
  return dict(project="Campus",site="Site",site_psets={"DCD_Networks":{"json":network}},
              buildings=items)
