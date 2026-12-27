"""Small-displacement rectangular diaphragm model, using inches, kips and a plan grid in feet."""


def slope(xi,eta):
  import numpy as np
  x=np.array([-1.,1.,1.,-1.])
  y=np.array([-1.,-1.,1.,1.])
  # Derivatives with respect to a unit-width square.
  dx=x*(1.+eta*y)/2.
  dy=y*(1.+xi*x)/2.
  b=np.zeros((3,8))
  b[0,::2]=b[2,1::2]=dx
  b[1,1::2]=b[2,::2]=dy
  return b


def stiffness():
  import numpy as np
  matrices=np.zeros((3,8,8))
  points=(-3**-.5,3**-.5)
  for xi in points:
    for eta in points:
      b=slope(xi,eta)
      matrices+=b[:,:,None]*b[:,None,:]*.25
  return matrices


def diaphragm(cells,step,rigidity,bars,springs,ncases,loads):
  """Assemble on occupied grid cells. Nodes carry two translations. Return signed fields.

  cells gives integer lower-left indices. rigidity gives EAx, EAy, G in kip/in.
  bars are node-index pairs and axial rigidity in kips. Springs are triples
  (node index pair, axis, k in kip/in), with an individual reaction for each.
  loads(coords, corner_ids, index) returns applied nodal kips [node, axis, case].
  """
  import numpy as np
  from scipy.sparse import coo_matrix
  from scipy.sparse.linalg import splu
  def require(test,label):
    if not test:raise ValueError(label)
  grid=np.asarray(cells)
  n=len(grid)
  require(1<=n<=25000 and grid.shape==(n,2) and np.issubdtype(grid.dtype,np.integer)
          and np.max(np.abs(grid))<100000 and len(set(map(tuple,grid)))==n,'mesh')
  require(0<step<10000 and 1<=ncases<=64,'scale or cases')
  square=np.array([[0,0],[1,0],[1,1],[0,1]])
  nodes,inv=np.unique((grid[:,None,:]+square).reshape(-1,2),axis=0,return_inverse=True)
  conn=inv.reshape(n,4)
  index={tuple(p):i for i,p in enumerate(nodes.tolist())}
  coords=nodes.astype(float)*step
  dofs=(2*conn[:,:,None]+np.arange(2)).reshape(n,8)
  count=2*len(nodes)
  d=np.broadcast_to(np.asarray(rigidity,dtype=float),(n,3))
  require(np.isfinite(d).all() and np.all(d>0),'positive membrane rigidity')
  ke=d@stiffness().reshape(3,64)
  rows=[np.repeat(dofs,8,axis=1).ravel()]
  cols=[np.tile(dofs,(1,8)).ravel()]
  data=[ke.ravel()]
  links=[]
  factors=[]
  for start,end,ea in bars:
    require(tuple(start) in index and tuple(end) in index and ea>0,'bar')
    row=np.array(end)-start
    require(abs(row).sum()==1,'split bars at grid lines')
    axis=int(np.argmax(abs(row)))
    links.append([2*index[tuple(pt)]+axis for pt in (start,end)])
    factors.append(float(ea)/(12.*step))
  if links:
    a,b=np.asarray(links,dtype=int).T
    k=np.asarray(factors)
    rows.append(np.r_[a,b,a,b])
    cols.append(np.r_[a,b,b,a])
    data.append(np.r_[k,k,-k,-k])
  sk=[];sd=[]
  for pt,axis,rate in springs:
    require(tuple(pt) in index and axis in (0,1) and rate>0,'support')
    sd.append(2*index[tuple(pt)]+axis)
    sk.append(rate)
  require(len(sd)>=3 and set(i%2 for i in sd)=={0,1},'support directions')
  sd=np.asarray(sd,dtype=int)
  sk=np.asarray(sk,dtype=float)
  xy=coords[sd//2]
  mode=np.column_stack([sd%2==0,sd%2==1,np.where(sd%2,xy[:,0],-xy[:,1])])
  require(np.linalg.matrix_rank(mode)==3,'free rigid mode')
  rows.append(sd)
  cols.append(sd)
  data.append(sk)
  K=coo_matrix((np.concatenate(data),(np.concatenate(rows),np.concatenate(cols))),shape=(count,count)).tocsc()
  K.eliminate_zeros()
  require(np.isfinite(K.data).all(),'invalid stiffness')
  rhs=np.asarray(loads(coords,conn,index),dtype=float)
  require(rhs.shape==(len(nodes),2,ncases) and np.isfinite(rhs).all(),'load shape')
  f=rhs.reshape(count,ncases)
  lu=splu(K,permc_spec='MMD_AT_PLUS_A')
  u=lu.solve(f)
  require(np.isfinite(u).all(),'excess movement')
  residual=K@u-f
  reaction=sk[:,None]*u[sd]
  net=f.copy()
  np.add.at(net,sd,-reaction)
  net=net.reshape(rhs.shape)
  imbalance=net.sum(axis=0)
  twist=coords[:,0]@net[:,1,:]-coords[:,1]@net[:,0,:]
  scale=np.maximum(np.abs(f).sum(axis=0),1.)
  error=max(np.max(abs(residual)/scale),np.max(abs(imbalance)/scale),
            np.max(abs(twist)/scale)/max(1.,np.abs(coords).max()))
  require(error<2e-6,'force or torque imbalance')
  shear=np.zeros((n,ncases))
  for j,v in enumerate(slope(0.,0.)[2]):
    shear+=v*u[dofs[:,j]]
  shear*=d[:,2,None]*(1000./step)
  axial=k[:,None]*(u[b]-u[a]) if links else np.empty((0,ncases))
  disp=u.reshape(rhs.shape)
  reference=np.asarray([reaction[sd%2==j].sum(axis=0)/sk[sd%2==j].sum() for j in (0,1)])
  return dict(coords=coords,conn=conn,shear=shear,disp=disp,reaction=reaction,axial=axial,
              loaded=rhs,relative=disp-reference,error=float(error),balance=imbalance,moment=twist)


def torque(coords,weights,moments):
  import numpy as np
  w=np.asarray(weights,dtype=float)
  if w.ndim!=1 or len(w)!=len(coords) or w.min()<0 or w.sum()<=0:
    raise ValueError('invalid torsion weights')
  arm=coords-np.average(coords,axis=0,weights=w)
  polar=np.sum(w*np.sum(arm**2,axis=1))
  if not polar>0:raise ValueError('zero polar inertia')
  rot=np.column_stack([-arm[:,1],arm[:,0]])*w[:,None]/polar
  return rot[:,:,None]*np.asarray(moments)[None,None,:]


def assemble(model,props,level,choices,bars,*,local_spacing=False,snap=round,alternate=False,detail=None):
  import numpy as np
  step=props['levels'][level]
  def require(test,reason):
    if not test:raise ValueError(reason)
  def grid(x):
    i=round(x/step)
    require(abs(i*step-x)<.0001,'off-grid edge')
    return i
  def edges(points):
    a,b=[tuple(map(grid,q)) for q in points]
    a,b=sorted([a,b])
    require((a[0]==b[0])!=(a[1]==b[1]),'axis-aligned segment')
    axis=int(a[0]==b[0])
    fixed=a[1-axis]
    def node(t):return (fixed,t) if axis else (t,fixed)
    return axis,fixed,[(node(t),node(t+1)) for t in range(a[axis],b[axis])]
  rings=model['rings_ft']
  all_edges=[edges([a,b]) for ring in rings for a,b in zip(ring,ring[1:])]
  def inside(x,y):
    return sum(axis==1 and x<fixed and segs[0][0][1]<y<segs[-1][1][1]
               for axis,fixed,segs in all_edges)%2==1
  width,height=[grid(max(row)) for row in zip(*rings[0])]
  require(0<width*height<=30000,'mesh size')
  require(min(map(min,rings[0]))==0,'grid origin')
  cells=[];zones=[];mat=[]
  es=props['Es']
  fx=props['framing']['east-west'];fy=props['framing']['north-south']
  for j in range(height):
    for i in range(width):
      if not inside(i+.5,j+.5):continue
      x,y=(i+.5)*step,(j+.5)*step
      zone,=[k for k,(l,b,r,t) in model['zones'].items() if l<=x<r and b<=y<t]
      cells.append((i,j));zones.append(zone)
      gap=props['special'] if local_spacing and props['span'][zone]==props['special'] else fy['space']
      mat.append([es*fx['area']/fx['space']/12,es*fy['area']/gap/12,
                  props['decks'][choices[zone]]['g']*props['adjustment'][zone]])
  zones=np.asarray(zones)
  require(all(abs(np.count_nonzero(zones==z)*step**2-v)<.001 for z,v in model['area_sf'].items()),'zone area')
  rods=[];members={}
  for key,line in model['lines'].items():
    start=len(rods)
    _,_,segs=edges(line['ends'])
    rods.extend((a,b,es*props['steel'][bars[key]]['area']) for a,b in segs)
    members[key]=slice(start,len(rods))
  walls=model['wall_lines']
  sides={k:edges(w['ends']) for k,w in walls.items()}
  springs=[];groups=[]
  for pier in model['piers']:
    key=pier['line']
    axis,fixed,segs=sides[key]
    station=int(snap(round((pier['s0_ft']+pier['s1_ft'])/(2*step),7)))
    node=(fixed,station) if axis else (station,fixed)
    require(segs[0][0][axis]<=station<=segs[-1][1][axis],'pier out of bounds')
    springs.append((node,axis,pier['k_kip_per_in']))
    groups.append(key)
  cases=model['scenarios']
  def loads(coords,conn,index):
    f=np.zeros((len(coords),2,len(cases)))
    for key,line in walls.items():
      _,_,segs=sides[key]
      q=np.asarray([s['roof_plf_signed_inward'][key]/1000 for s in cases.values()])
      force=np.outer(line['normal'],q)
      for a,b in segs:
        f[[index[a],index[b]]]+=force*(step*.5)
    moments=[s['extra_torsion_kip_ft'] for s in cases.values()]
    f+=torque(coords,np.bincount(conn.ravel())*step**2/4,moments)
    require(np.max(np.abs(f.sum(axis=0).T-np.asarray([s['force_xy_kip'] for s in cases.values()])))<1e-6,
            'nodal load mismatch')
    return f
  ans=diaphragm(cells,step,mat,rods,springs,len(cases),loads)
  shear=abs(ans['shear'])
  reaction=ans['reaction']
  axial=ans['axial']
  lines={k:reaction[np.asarray(groups)==k].sum(axis=0) for k in walls}
  centres=np.asarray(cells)+.5
  stations={}
  for line,(axis,fixed,segs) in sides.items():
    lo,hi=segs[0][0][axis],segs[-1][1][axis]
    candidates=np.flatnonzero((np.abs(centres[:,1-axis]-fixed)==.5)&(lo<centres[:,axis])&(centres[:,axis]<hi))
    require(len(candidates)==len(segs),'wall edge count')
    for s in model['stations']:
      distance=np.abs(centres[candidates,axis]-lo-s*(hi-lo))
      near=candidates[distance==distance.min()]
      stations[line,s]=shear[near[-1 if alternate else 0]]
  if detail is not None:detail.update(grid=cells,shear=shear.max(axis=1),stations=stations)
  zone_peak={z:float(shear[zones==z].max()) for z in choices}
  tension={k:float(axial[sl].max(initial=0.)) for k,sl in members.items()}
  compression={k:float(-axial[sl].min(initial=0.)) for k,sl in members.items()}
  bars_abs={k:abs(axial[sl]).max(axis=0) for k,sl in members.items()}
  peaks={k:int(np.argmax(abs(s))) for k,s in bars_abs.items()}
  zone_case={z:int(shear[zones==z].max(axis=0).argmax()) for z in choices}
  translations=np.asarray([abs(r)/s[2] for r,s in zip(reaction,springs)])
  return dict(level=level,h=step,nel=len(cells),nodes=len(ans['coords']),peak=float(shear.max()),zones=zone_peak,
      walls=lines,stations=stations,tension=tension,compression=compression,bars=bars_abs,
      reactions=reaction,drift=abs(ans['relative']).max(axis=0),pier=float(translations.max()),
      closure=ans['error'],zone_case=zone_case,bar_case=peaks)


def supports(model,props,result):
  import numpy as np,math
  if not props['min_count']:raise ValueError('minimum embed count')
  legs=model['piers']
  records={}
  h=model['deck_ft']
  for mark,panel in model['panels'].items():
    length=panel['s1']-panel['s0']
    selection=[i for i,p in enumerate(legs) if p['panel']==mark]
    if not selection:raise ValueError('missing panel legs')
    force=abs(result['reactions'][selection].sum(axis=0))
    demand=float(force.max())
    capacity=length*props['base']
    gross=length*panel['top']*(panel['thickness_in']/12)*props['concrete']/1000
    moment=demand*h
    stabilizing=props['asd']*gross*length*.5
    tie=(moment-stabilizing)>1e-7
    base=stabilizing+float(tie)*props['tie']*length
    embeds=max(props['min_count'],math.ceil(length/props['spacing']-1e-9),math.ceil(demand/props['embed']-1e-9))
    records[mark]=dict(governing=int(force.argmax()),legs=len(selection),demand=demand,capacity=capacity,embeds=embeds,weight=gross,
                       overturn=moment,resisting=base,tiedown=tie,util=max(demand/capacity,moment/base))
  return records

"""Select installed components by re-solving the load cases for each trial."""


def estimate(model,props,decks,bars,result):
  import math
  panels=supports(model,props,result)
  deck=props['decks']
  steel=props['steel']
  rows=[]
  for code in sorted(set(decks.values())):
    rows.append(['Deck sf - '+code,sum(model['area_sf'][k] for k,v in decks.items() if v==code),deck[code]['cost']])
  for code in sorted(set(bars.values())):
    length=sum(model['lines'][k]['length_ft'] for k,v in bars.items() if v==code)
    rows.append(['Installed steel lb - '+code,length*steel[code]['weight'],props['steel_rate']])
  rows.append(['E1 embeds',sum(p['embeds'] for p in panels.values()),props['embed_rate']])
  rows.append(['T1 pairs',sum(p['tiedown'] for p in panels.values()),props['tie_rate']])
  for row in rows:row.append(row[1]*row[2])
  usd=sum(row[-1] for row in rows)
  checks={
    'deck':max(result['zones'][k]/deck[v]['cap'] for k,v in decks.items()),
    'steel':max(max(result['tension'][k]/steel[v]['ten'],result['compression'][k]/steel[v]['comp']) for k,v in bars.items()),
    'connection':max(p['util'] for p in panels.values()),
    'roof':float(result['drift'].max()/props['deflection']),
    'pier':float(result['pier']*props['drift_limit']/(model['deck_ft']*12)),
    'types':len(set(decks.values()))/props['type_cap'],'usd':usd/props['budget']}
  if not all(math.isfinite(v) for v in checks.values()):raise ValueError('check material schedule')
  return dict(usd=usd,checks=checks,decks=decks,bars=bars,panels=panels,cost=rows,results=result)


def design_roof(model,props,emit=None):
  deck=props['decks']
  steel=props['steel']
  stock=sorted(deck,key=lambda k:deck[k]['cost'])
  sections=sorted(steel,key=lambda k:steel[k]['cost'])
  areas=model['area_sf']
  lines=model['lines']
  level=props['report']
  count=0
  feasible=[]
  tested={}
  def assess(d,b):
    nonlocal count
    key=tuple(sorted(d.items())),tuple(sorted(b.items()))
    if key in tested:return tested[key]
    if len(set(d.values()))>props['type_cap']:return
    response=assemble(model,props,level,d,b)
    z=estimate(model,props,d,b,response)
    count+=1
    tested[key]=z
    if max(z['checks'].values())<=1.:feasible.append(z)
    if emit:emit(count,z)
    return z
  thin=dict.fromkeys(areas,stock[0])
  small=dict.fromkeys(lines,sections[0])
  first=assess(thin,small)
  bars=small.copy()
  # Start at the wall attracting the highest base shear per unit capacity.
  for mark,rec in first['panels'].items():
    if rec['demand']<=rec['capacity']*.98:continue
    line=model['wall_lines'][model['panels'][mark]['line']]
    for k,p in lines.items():
      if sorted(p['ends'])==sorted(line['ends']):bars[k]=max(sections,key=lambda s:steel[s]['area'])
  for k,v in small.items():
    r=first['results']
    if max(r['compression'][k]/steel[v]['comp'],r['tension'][k]/steel[v]['ten'])>1:bars[k]=sections[-1]
  # Retain uniform layouts as controls and as fallbacks for the mixed search.
  runs=[]
  for code in stock:
    z=assess(dict.fromkeys(areas,code),bars)
    runs.append(z)
    if feasible:break
  if not feasible:raise ValueError('review framing and panel loads')
  def penalty(z):
    return z['usd']+props['budget']*sum(max(v-1.,0.) for v in z['checks'].values())
  def best():
    return min(feasible,key=lambda z:z['usd'])
  def setzone(z,k,v):
    return assess({**z['decks'],k:v},z['bars'])
  baseline=best()
  near=min(runs,key=penalty)
  if near is baseline and len(runs)>1:near=min(runs[:-1],key=penalty)
  options=[]
  # Test distributed improvements where stiffness most reduces movement.
  strongest=max(stock,key=lambda s:deck[s]['g'])
  for k in areas:
    r=setzone(near,k,strongest)
    if r:options.append((penalty(r),k,r))
  for _,k,r in sorted(options)[:3]:
    g0=deck[near['decks'][k]]['g']
    target=near['checks']['roof']
    improvement=target-r['checks']['roof']
    fraction=min(1.,max(0.,(target-.995)/max(.001,improvement)))
    g=1/((1-fraction)/g0+fraction/deck[strongest]['g'])
    for c in sorted((s for s in stock if deck[s]['g']>g0),key=lambda s:abs(deck[s]['g']-g))[:2]:
      setzone(near,k,c)
  # Try individual reductions, counting all changes in embeds and tie-downs.
  for _ in range(2):
    start=best()
    choices=[]
    for k,old in start['decks'].items():
      demand=start['results']['zones'][k]
      acceptable=[c for c in stock if deck[c]['cost']<deck[old]['cost']
                  and deck[c]['cap']>=.90*demand]
      for c in dict.fromkeys(acceptable[:1]+acceptable[-1:]):
        z=setzone(start,k,c)
        if z and penalty(z)<start['usd']:choices.append((penalty(z),k,c))
    for _,k,c in sorted(choices):
      if deck[c]['cost']<deck[best()['decks'][k]]['cost']:setzone(best(),k,c)
    if start is best():break
  for k,v in best()['bars'].items():
    if v==sections[0]:continue
    for c in sections[:sections.index(v)][::-1]:
      r=assess(best()['decks'],{**best()['bars'],k:c})
      if r['checks']['connection']>1.02:break
  # Explore low-cost neighbours where one local upgrade may save hardware.
  def priority(z):
    return penalty(z)+props['budget']*sum(max(0.,z['checks'][k]-.987) for k in ('connection','deck','roof','steel'))
  def preferred():
    return min(feasible,key=priority)
  for _ in range(2):
    old=preferred()
    for k,v in old['decks'].items():
      i=stock.index(v)
      for nextcode in stock[max(0,i-1):i]+stock[i+1:i+2]:
        setzone(old,k,nextcode)
    if old is preferred():break
  # Validate the selected layout on both sides of the reporting mesh.
  keys=list(model['scenarios'])
  idx=keys.index(props['case'])
  wall=props['wall']
  for z in sorted(feasible,key=priority)[:6]:
    # Bound the effect of treating a special joist bay as denser framing.
    alt=assemble(model,props,level,z['decks'],z['bars'],local_spacing=True)
    check=estimate(model,props,z['decks'],z['bars'],alt)
    if max(check['checks'].values())>1:continue
    if any(v['embeds']>z['panels'][k]['embeds'] or
           v['tiedown']>z['panels'][k]['tiedown'] for k,v in check['panels'].items()):continue
    z.update(local_drift=float(alt['drift'].max()),local_shear=alt['peak'])
    make=lambda l:assemble(model,props,l,z['decks'],z['bars'])
    studies={l:(z['results'] if l==level else make(l)) for l in props['levels']}
    fine=studies[min(studies,key=lambda l:studies[l]['h'])]
    force=fine['walls'][wall][idx]
    change=float(abs(force-z['results']['walls'][wall][idx])/max(1e-10,abs(force)))
    if change>props['limit']:continue
    z.update(delta=change,trials=count,valid=len(feasible),meshes=studies,first=first['checks'],
      initial_cost=first['usd'],uniform=baseline['usd'],panel_limit=max(first['panels'],key=lambda k:first['panels'][k]['util']))
    return z
  raise ValueError('mesh convergence review')



def verify_strip(props):
  """Run the published two-way strip problem before the irregular building."""
  import re,numpy as np
  s=props['control'].replace(',','')
  def get(rule):
    return float(re.search(rule,s)[1])
  step=get(r'mesh H = ([\d.]+)')
  L=get(r'diaphragm ([\d.]+) ft')
  B=get(r'by ([\d.]+) ft')
  nx,ny=round(L/step),round(B/step)
  if not (0<nx*ny<=10000 and L==nx*step and B==ny*step):raise ValueError('verification mesh')
  material=[get(r'EAx = ([\d.]+)')/12,get(r'EAy = ([\d.]+)')/12,get(r"G' = ([\d.]+)")]
  ea=get(r'bars of A = ([\d.]+)')*props['Es']
  k=get(r'each of k = ([\d.]+)')
  def stops(axis):
    line=re.search('at '+axis+r' = ([\d. and]+) ft resisting',s)[1]
    return [round(float(x)/step) for x in re.findall(r'[\d.]+',line)]
  mesh=[(x,y) for y in range(ny) for x in range(nx)]
  rods=[((x,y),(x+1,y),ea) for x in range(nx) for y in (0,ny)]
  rods+=[((x,y),(x,y+1),ea) for y in range(ny) for x in (0,nx)]
  springs=[((x,y),0,k) for y in (0,ny) for x in stops('x')]
  n=len(springs)
  springs.extend(((x,y),1,k) for x in (0,nx) for y in stops('y'))
  left=get(r'line load of ([\d.]+) kip/ft')
  right=get(r'line and ([\d.]+) kip/ft')
  def loads(coords,conn,idx):
    rhs=np.zeros((len(coords),2,1))
    for y,w in ((0,left),(ny,-right)):
      for x in range(nx):rhs[[idx[x,y],idx[x+1,y]],1,0]+=w*step*.5
    return rhs
  r=diaphragm(mesh,step,material,rods,springs,1,loads)
  values=[len(mesh),len(r['coords']),float(r['loaded'][:,1,:].sum()),
          *map(float,r['reaction'][n:,0].reshape(2,-1).sum(axis=1)),
          float(abs(r['shear']).max()),float(abs(r['axial']).max()),float(abs(r['disp'][:,1,:]).max())]
  expected=re.findall(r'\d+(?:\.\d+)?',s.split('elements / nodes')[1].split(' in VE-1')[0])
  if len(expected)!=10 or float(expected[3])!=0 or float(expected[5])!=L:
    raise ValueError('review verification table')
  values_ref=[x for i,x in enumerate(expected) if i not in (3,5)]
  if not all(round(v,len(e.partition('.')[2]))==float(e) for v,e in zip(values,values_ref)):
    raise ValueError('check membrane and support recovery')
  return dict(ref=values_ref,actual=values)
