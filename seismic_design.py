"""Seismic weight and inertial load factors for a one-level untopped deck."""


def site(root,g,tab):
  import json,re,subprocess,math
  p=root/'project'
  def require(s,why):
    if not s:raise ValueError(why)
  def pdf(glob,library=False):
    f,=((root/'library') if library else p).rglob(glob)
    try:
      raw=subprocess.check_output(['pdftotext','-layout','-enc','UTF-8','-','-'],input=f.read_bytes(),timeout=12)
      return ' '.join(raw.decode().split())
    except (OSError,subprocess.SubprocessError,UnicodeError):
      import pymupdf
      with pymupdf.open(str(f)) as doc:
        return ' '.join(' '.join(page.get_text() for page in doc).split())
  def num(s,pattern):
    match=re.search(pattern,s)
    require(match,'check '+pattern)
    return float(match.group(1).rstrip('.').replace(',',''))
  spec=pdf('SDC-*_REV*.pdf')
  f,=[f for f in p.rglob('S-201*.dxf') if 'SUPERSEDED' not in f.name]
  plan=f.read_text()
  seat=num(plan,r"JOISTS AT (\d+)'-0")
  require('JOIST SEATS AT THE PRECAST PANELS' in plan and seat in tab['spacing_ft'],'seat module')
  project=spec.split(' DOCUMENT ')[0].strip()
  require(2<len(project)<100,'project title')
  dap=pdf('DAP-*_REV*.pdf')
  require('traditional provisions' in spec and 'bare steel deck' in spec and
          '5 % of the plan' in spec and '12.10.1 and 12.10.2' in spec and
          'flexible, rigid and' in spec and '2 x 2 Gauss' in dap,'basis')
  category=re.search('assigned Risk Category ([IVX]+)',spec)[1]
  site_class=re.search('is Site Class ([A-F])',spec)[1]
  lat,lon=map(float,re.search(r'latitude ([-.\d]+), longitude ([-.\d]+) ',spec).groups())
  ie=num(spec,r'Ie = ([\d.]+)')
  sels=[]
  for path in p.glob('*_seismic/USGS*.json'):
    x=json.loads(path.read_bytes())
    r=x['request']
    q=r['parameters']
    if (r['referenceDocument']=='ASCE7-22' and r['status']=='success' and
        q['riskCategory']==category and q['siteClass']==site_class and
        q['latitude']==lat and q['longitude']==lon):sels.append((path.name,x['response']['data']))
  (station,params),=sels
  sds,sd1,one=[params[k] for k in ('sds','sd1','s1')]
  require(category=='III' and site_class=='D' and .33<=sds<.50 and sd1>=.2 and
          0<one<.6 and params['sdc']=='D','review seismic category')
  h=g['deck_ft']
  period=.020*h**.75
  require(0<period<params['tl'] and 'reduced by 0.5' in spec,'period')
  ufc=pdf('UFC*Structural*.pdf',True)
  require(re.search(r'Intermediate precast shear walls.{0,125}4 2-1/2 4 NL NL 40',ufc) and
          re.search(r'Special reinforced concrete shear.{0,105}5 2-1/2 5 NL NL 160',ufc),
          'verify wall system table')
  systems={}
  for mark,r,cd,limit in [('intermediate_precast',4.,4.,40.),('special_precast',5.,5.,160.)]:
    if h>limit or mark not in tab['rates']:continue
    upper=sd1*ie/(period*r)
    lower=max(.044*sds*ie,.01)
    cs=max(lower,min(sds*ie/r,upper))
    coeff=min(.4*sds*ie,max(cs,.2*sds*ie))
    systems[mark]=dict(R=r,cd=cd,omega=2.,cap_ft=limit,cs=cs,upper=upper,lower=lower,coeff=coeff)
  require(systems and tab['format']=='LRFD','system')
  return dict(vp=vp_check(dap),seat=seat,project=project,sds=sds,sd1=sd1,s1=one,ie=ie,sdc=params['sdc'],category=category,site_class=site_class,
            period=period,systems=systems,source=station,drift_ratio=.015,
            ecc=num(spec,r'eccentricity of ([\d.]+) %')/100,
            displacement=num(spec,r'permissible value is ([\d.]+) in'),
            membrane=num(dap,r'=\s*([\d,]+) kip/in is the smeared'),
            E=num(dap,r'E = ([\d,]+) ksi'),fc=num(dap,r'([\d,]+) psi, cracked')/1000)


def weights(g,t,site,system):
  h=g['deck_ft']
  height=g['top_ft']
  sizes=[g['width_ft'],g['depth_ft']]
  trib=height**2/(2*h)
  wall_plf=trib*t['wall_psf']
  extra=wall_plf-h*.5*t['wall_psf']
  roof=g['net_sf']*t['roof_psf']/1000
  machines=sum(v['weight_lb'] for v in t['rtu'].values() if int(v['phase'])==1)/1000
  later=sum(v['weight_lb'] for v in t['rtu'].values() if int(v['phase'])==2)/1000
  cfg=site['systems'][system]
  total=roof+machines+2*sum(sizes)*wall_plf/1000
  wpx={k:roof+machines+2*sizes[1-i]*wall_plf/1000 for i,k in enumerate('XY')}
  fpx={k:cfg['coeff']*wpx[k] for k in 'XY'}
  span={k:sizes[1-i] for i,k in enumerate('XY')}
  ka={k:min(2.,1+span[k]/100) for k in span}
  anchor={k:max(.4*site['sds']*ka[k]*site['ie'],.2*site['ie'])*wall_plf for k in ka}
  return dict(weight=total,roof=roof,rtu=machines,reserve=later,trib_ft=trib,wall_plf=wall_plf,
              parapet_plf=extra,V=cfg['cs']*total,wpx=wpx,fpx=fpx,span=span,ka=ka,
              line={k:1000*fpx[k]/span[k] for k in 'XY'},anchor=anchor)


def bill(g,t,a,system,deck,steel,joints,result):
  import math
  rates=t['rates']
  paid={}
  proportions={}
  def add(mark,qty):
    if not qty:return
    paid[mark]=paid.get(mark,0.)+qty
  dead=weights(g,t,a,system)
  walls={}
  estimates={}
  for k,line in g['wall_lines'].items():
    tag,n=joints[k]
    segs=g['segments'][k]
    count=sum(len(s['panels']) for s in segs)
    count_orig=sum(v['wall']==k for v in g['panels'].values())
    joints_count=count-len(segs)
    add(system,count)
    if n:
      if (n not in t['joint_counts'] or t['joints'][tag]['qualification']!=system):
        raise ValueError('unqualified joint')
      joint_cap=t['joints'][tag]['capacity_kip']*n
      joint_ratio=result['joints'][k]/joint_cap
      add(tag,n*joints_count)
    else:
      if tag!='JC0' or result['joints'][k]>1e-8:raise ValueError('isolation detail')
      joint_ratio=0.
    duty=result['ties'][k]
    options=sorted(t['bases'],key=rates.get)
    base=next((q for q in options if t['bases'][q]['capacity_kip']>=duty*1.015),options[-1])
    add(base,count)
    length=line['length']
    out_axis='Y' if line['axis']=='X' else 'X'
    plf=dead['anchor'][out_axis]
    # Match all drawn interior endpoints. Straps at intermediate stations need blocked tie seats.
    def fits(q,s):
      positions=line['support_ft']
      if any(abs(x/s-round(x/s))>1.e-7 for x in [length,*positions]):return False
      if 'joist seat' in t['descriptions'][q].lower():
        return len(positions)+1==round(length/s) and s==a['seat']
      return 'tie' in t['descriptions'][q].lower()
    choices=[(rates[q]*round(length/s),q,s) for q,rec in t['anchors'].items() for s in t['spacing_ft']
            if fits(q,s) and rec['capacity_kip']>=s*plf/1000*1.015]
    _,anchor,spacing=min(choices)
    add(anchor,round(length/spacing))
    # Continue the tie to the opposite side. Trimmer bars take interrupted ties.
    span=spacing
    depth=g['mesh_ft']
    walls[k]=dict(joint_connector=tag,connectors_per_joint=n,base_anchor=base,wall_anchor=anchor,
          wall_anchor_spacing_ft=spacing,subdiaphragm_span_ft=span,subdiaphragm_depth_ft=depth)
    checks={'base tie-down':duty/t['bases'][base]['capacity_kip'],'joint slip connector':joint_ratio,
            'wall anchorage':spacing*plf/1000/t['anchors'][anchor]['capacity_kip'],
            'storey drift':result['drift'][k]/(12*g['deck_ft']*a['drift_ratio'])}
    for item,ratio in checks.items():proportions[k+' '+item]=ratio
    extra=(count_orig-count)*(rates[system]+rates[base]+(n*rates[tag] if n else 0.))
    estimates[k]=dict(count=count,ticket_count=count_orig,qty_change_usd=extra,joints=joints_count,
                      normal=out_axis,checks=checks,governing=max(checks,key=checks.get))
  for k,d in deck.items():
    add(d,g['area_sf'][k])
    proportions[k]=result['zones'][k]/t['deck'][d]['capacity_plf']
  for k,q in steel.items():
    if q=='C0':
      if g['lines'][k]['required'] or result['members'][k]>1.e-7:raise ValueError('required line')
      continue
    add(q,g['lines'][k]['length_ft'])
    proportions[k]=result['members'][k]/t['steel'][q]['capacity_kip']
  usd=sum(rates[q]*n for q,n in paid.items())
  proportions['installed cost']=usd/t['cap_usd']
  proportions['movement']=result['shift']/a['displacement']
  # Screen the same hardware with first-phase plant already on the fastened side.
  early=result['early']
  extra=[early['shift']/a['displacement']]
  extra.extend(early['zones'][k]/t['deck'][d]['capacity_plf'] for k,d in deck.items())
  extra.extend(early['members'][k]/t['steel'][q]['capacity_kip'] for k,q in steel.items() if q!='C0')
  for k,row in walls.items():
    extra.extend([early['ties'][k]/t['bases'][row['base_anchor']]['capacity_kip'],
                  early['drift'][k]/(12*g['deck_ft']*a['drift_ratio'])])
    tag,n=joints[k]
    if n:extra.append(early['joints'][k]/(n*t['joints'][tag]['capacity_kip']))
  proportions['early installation']=max(extra)
  if not all(math.isfinite(v) and v>=0 for v in proportions.values()):raise ValueError('nonfinite demand ratio')
  return dict(system=system,deck=deck,steel=steel,joints=joints,walls=walls,weight=dead,panel_details=estimates,
              usd=usd,alternate_usd=usd+sum(v['qty_change_usd'] for v in estimates.values()),
              quantities=paid,checks=proportions,response=result)


def shortlist(g,t,a,emit=None):
  rates=t['rates']
  material=sorted(t['deck'],key=rates.get)
  stock=sorted(t['steel'],key=rates.get)
  base=stock[0]
  steel={k:(base if q['required'] else 'C0') for k,q in g['lines'].items()}
  nwall=sum(len(s['panels']) for w in g['segments'].values() for s in w)
  floor=g['net_sf']*rates[material[0]]+sum(q['length_ft']*rates[base] for q in g['lines'].values() if q['required'])
  floor+=nwall*min(rates[k] for k in t['bases'])+sum(w['length'] for w in g['wall_lines'].values())*min(rates[k] for k in t['anchors'])/max(t['spacing_ft'])
  lower={s:floor+nwall*rates[s] for s in a['systems']}
  trials=[];cache={}
  def solve(system,deck,bars,joints):
    key=(system,tuple(sorted(deck.items())),tuple(sorted(bars.items())),tuple(sorted(joints.items())))
    if key in cache:return cache[key]
    res=envelope(g,t,a,system,deck,bars,joints)
    z=bill(g,t,a,system,deck,bars,joints,res)
    trials.append(z)
    cache[key]=z
    if emit:emit(len(trials),z)
    return z
  def merit(z):
    return z['usd']+t['cap_usd']*sum(max(0.,v-.97) for v in z['checks'].values())
  feasible=lambda z:max(z['checks'].values())<=1. and z['alternate_usd']<=t['cap_usd']
  def best():
    return min((z for z in trials if feasible(z)),key=merit,default=None)
  for system in sorted(a['systems'],key=lower.get):
    if lower[system]>t['cap_usd']:continue
    connectors=sorted((q for q,r in t['joints'].items() if r['qualification']==system),key=rates.get)
    layouts=[(q,min(t['joint_counts'])) for q in connectors]
    if system=='intermediate_precast':layouts.insert(0,('JC0',0))
    for layout in layouts:
      joints=dict.fromkeys(g['wall_lines'],layout)
      bars=steel.copy()
      d=dict.fromkeys(g['zones'],material[-1])
      r=solve(system,d,bars,joints)
      for _ in range(3):
        bars={k:next((q for q in stock if t['steel'][q]['capacity_kip']>=r['response']['members'][k]*1.06),stock[-1])
              if v!='C0' else v for k,v in bars.items()}
        d={k:next((q for q in material if t['deck'][q]['capacity_plf']>=v*1.05),material[-1])
           for k,v in r['response']['zones'].items()}
        nt=solve(system,d,bars,joints)
        if nt is r:break
        r=nt
      if layout[1] and best():break
  if not best():raise ValueError('review system, deck movement or anchors')
  first=best()
  if max(first['checks'].values())>.97:
    for k in g['zones']:
      i=material.index(first['deck'][k])
      if i+1<len(material):
        solve(first['system'],{**first['deck'],k:material[i+1]},first['steel'],first['joints'])
  for _ in range(2):
    prev=best()
    for k in sorted(g['zones'],key=lambda z:-g['area_sf'][z]):
      z=best()
      c=z['deck'][k]
      i=material.index(c)
      if i:solve(z['system'],{**z['deck'],k:material[i-1]},z['steel'],z['joints'])
    if prev is best():break
  z=best()
  z.update(trials=len(trials),passing=sum(feasible(r) for r in trials),lower=lower,
           first_usd=first['usd'],strongest=trials[0]['usd'])
  return z
