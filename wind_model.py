def read_model(root):
  """Read an issued orthogonal roof, panel and wind package. Stop on unsupported records."""
  import csv, hashlib, io, math, os, re, stat, statistics, subprocess
  from collections import Counter
  from pathlib import Path

  def require(ok,reason):
    if not ok:
      raise ValueError(reason)

  def one(seq,reason='missing or ambiguous record'):
    x=list(seq)
    require(len(x)==1,reason)
    return x[0]

  def match(pattern,text):
    m=re.search(pattern,text)
    require(m,'missing '+pattern[:50])
    return m

  def num(pattern,text):
    x=float(match(pattern,text)[1].replace(',',''))
    require(math.isfinite(x),'invalid value')
    return x

  def pdf(data):
    try:
      text=subprocess.check_output(['pdftotext','-layout','-enc','UTF-8','-','-'],
         input=data,stderr=subprocess.DEVNULL,timeout=8).decode()
    except (OSError,subprocess.SubprocessError,UnicodeError):
      text=''
    if not text.strip():
      try:
        import pymupdf as fitz
      except ImportError:
        import fitz
      with fitz.open(stream=data,filetype='pdf') as doc:
        text=' '.join(page.get_text('text') for page in doc)
    return ' '.join(text.replace('\u2212','-').replace('\u00ad','').split())

  p=Path(root)
  if p.name!='project':
    p=p/'project'
  require(p.is_dir() and not p.is_symlink(),'expected project directory')
  sha={}
  def read(pattern):
    f=one(p.glob(pattern),pattern)
    require(not any(q.is_symlink() for q in (f.parent,f.parent.parent)),'linked source directory')
    fd=os.open(f,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as src:
      s=os.fstat(fd)
      require(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=8<<20,'source size or type')
      raw=src.read(s.st_size+1)
      require(len(raw)==s.st_size and f.name not in sha,'source changed or duplicate')
    sha[f.name]=hashlib.sha256(raw).hexdigest()
    return pdf(raw) if f.suffix=='.pdf' else raw.decode('utf-8-sig')

  issued=read('*_admin/*Transmittal*.pdf')
  e=read('*_structural/*Design_Criteria*.pdf')
  survey=read('*_survey/*Site_Survey*.pdf')
  scan=read('*_survey/*Scan_Report*.pdf')
  wind=read('*_wind/*Boundary_Layer*.pdf')
  for role in ['Structural Design Criteria','Federated Model','Roof Line Scan Report','Boundary Layer Wind Study',
               'pressure coefficient data file','Topographic Wind Study','Roof Framing Plan']:
    match(re.escape(role)+r'.{0,30} \d{4}-\d\d-\d\d issued',issued)
  rev=match(r'Structural Design Criteria (\d+) \d{4}-\d\d-\d\d issued',issued)[1]
  require('Revision '+rev+',' in e and 'DIAPH-MT 1.0' in e,'criteria edition')
  for rule in ('R_roof = p * A * z / h','gross wall area',
               'inward normal','e * B * |F|','in the direction of the wind',
               'h^3 / (3 Ec I)','I = t L^3 / 12','A = t L','not to be included in the diaphragm'):
    require(rule in e,'unsupported criterion '+rule)
  require('clockwise from north' in wind and 'Positive is toward the surface' in wind and
          'p = q_h * Cp' in wind and 'p = q_p * GCpn' in wind,'pressure convention')
  speed=num(r'Basic wind speed V ([\d.]+) mph',read('*_admin/*AHJ*Letter*.pdf'))
  zt=num(r'is Kzt = ([\d.]+)\.',read('*_wind/*Topographic*.pdf'))
  mark=match(r'Site benchmark ([\w-]+) is',survey)[1]
  zg=num(r'\b'+re.escape(mark)+r' [\d.,]+ [\d.,]+ ([\d.,]+)',survey)
  ke=math.exp(-num(r'Ke = exp\(-([\d.]+)',e)*zg)
  kd=num(r'Kd = ([\d.]+)',e)
  asd=num(r'load combination ([\d.]+)W',e)
  factor=num(r'all line loads factored by ([\d.]+)',e)
  pressure=num(r'q\(z\) = ([\d.]+) \* Kz\(z\) \* Kzt \* Kd \* Ke \* V\^2',e)
  kz=match(r'Kz\(z\) = ([\d.]+) \* \(z / ([\d.]+)\)\^\(([\d.]+)/([\d.]+)\), z not taken less than ([\d.]+)',e)
  a0,b0,c0,d0,floor=map(float,kz.groups())
  def q(z):
    return pressure*a0*(max(z,floor)/b0)**(c0/d0)*zt*kd*ke*speed**2
  bands={b:(float(lo),float(hi)) for b,lo,hi in re.findall(r'(B\d+) = ([\d.]+) to ([\d.]+) ft',wind)}
  parapet=match(r'band identified (\w+) is the parapet',wind)[1]
  cases=re.findall(r'\b(W\d+) (\d+) deg \(([NESW]+)\) \d+ - (full pressure|torsional) ([+-][\d.]+|-)',e)
  azimuths={int(r[1]) for r in cases if r[3]=='full pressure'}
  require(cases and len({r[0] for r in cases})==len(cases) and
          len(cases)==len(re.findall(r'\bW\d+ \d+ deg',e)),'scenario table')
  require(0<asd<=1 and 0<factor<=1 and all(z>0 for z in (speed,zt,kd,ke,q(floor))),'wind inputs')

  # IFC4, global x/y, no rotated or translated panel placement.
  model=read('*_survey/*Federated*.ifc')
  require("FILE_SCHEMA(('IFC4'))" in model and 'IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.)' in model,'IFC units')
  data=dict(re.findall(r'^(#\d+)=(.*);',model,re.M))
  def refs(t):
    return re.findall(r'#\d+',t)
  def typed(s):
    return [k for k,v in data.items() if v.startswith('IFC'+s+'(')]
  def coords(k):
    return [float(v) for v in match(r'\(\(([^()]*)\)\)',data[k])[1].split(',')]
  for k in typed('AXIS2PLACEMENT3D'):
    point,*axes=refs(data[k])
    require(coords(point)[:2]==[0,0] and (not axes or list(map(coords,axes))==[[0,0,1],[1,0,0]]),'local IFC frame')
  items={}
  for k in typed('PROPERTYSINGLEVALUE'):
    name,value=match(r"\('([^']+)',\$,IFC\w+\(([^)]+)\)",data[k]).groups()
    items[k]=(name,value.strip("'"))
  props={k:dict(items[x] for x in refs(data[k])[1:]) for k in typed('PROPERTYSET')}
  objs={refs(data[k])[-2]:props[refs(data[k])[-1]] for k in typed('RELDEFINESBYPROPERTIES')}
  h=one(float(r['TopOfDeckElevationFt']) for r in objs.values() if 'TopOfDeckElevationFt' in r)
  require(h==num(r'Top of deck bearing is ([\d.]+) ft',scan)>0,'roof datum')
  z=0.
  for lo,hi in sorted(bands.values()):
    require(lo==z and hi>lo,'patch intervals')
    z=hi
  require(z==h and parapet not in bands,'wall and roof bands')
  def loop(k):
    xy=[[round(n/304.8,6) for n in coords(v)] for v in refs(data[k])]
    require(len(xy)>=5 and xy[0]==xy[-1] and all((x==u)!=(y==v) for (x,y),(u,v) in zip(xy,xy[1:])),'orthogonal rings')
    return xy
  profile=data[one(typed('ARBITRARYPROFILEDEFWITHVOIDS'))]
  outer,*voids=[loop(k) for k in refs(profile)]
  def area(poly):
    return sum(x*v-y*u for (x,y),(u,v) in zip(poly,poly[1:]))/2
  net=area(outer)-sum(abs(area(v)) for v in voids)
  require(net>0 and voids and min(outer)==[0,0],'roof orientation or origin')
  walls={}
  labels=re.findall(r'\b([NESW]\d*) \([^)]*?([xy]) = ([\d.]+)\)',e)
  for start,end in zip(outer,outer[1:]):
    (x,y),(u,v)=start,end
    side='N' if u<x else 'S' if u>x else 'E' if v>y else 'W'
    name=one(k for k,axis,z in labels if k.startswith(side) and
             (axis,float(z))==(('x',x) if x==u else ('y',y)))
    size=abs(u-x)+abs(v-y)
    require(name not in walls,'duplicate wall')
    walls[name]=dict(length=size,normal=[(y-v)/size,(u-x)/size],ends=[start,end])

  panels={}
  def ft(value):
    return round(float(value)/304.8,7)
  for k in typed('WALL'):
    r=objs[k]
    mark_id=r['PanelMark']
    top=ft(r['TopElevationMm'])
    require(float(r['BaseElevationMm'])==0 and top>=h and mark_id not in panels and
            r['WallLine'] in walls and float(r['ThicknessMm'])>0,'panel')
    panels[mark_id]=dict(line=r['WallLine'],s0=ft(r['StartStationMm']),s1=ft(r['EndStationMm']),
        top=top,thickness_in=float(r['ThicknessMm'])/25.4,openings=[])
  openings=set()
  for k in typed('RELVOIDSELEMENT'):
    parent,opening=refs(data[k])[-2:]
    r=objs[opening]
    openings.add(opening)
    panels[objs[parent]['PanelMark']]['openings'].append([ft(r[key+'StationMm']) for key in ('Start','End')])
  require(openings==set(typed('OPENINGELEMENT')),'unassigned openings')
  for label,rec in walls.items():
    pieces=sorted((m['s0'],m['s1']) for m in panels.values() if m['line']==label)
    i=int(bool(rec['normal'][0]))
    s0,s1=sorted(p[i] for p in rec['ends'])
    for low,high in pieces:
      require(abs(low-s0)<1e-5 and low<high,'station gap or overlap')
      s0=high
    require(abs(s0-s1)<1e-5,'panel station endpoint')

  minimum=num(r'leg narrower than ([\d.]+) ft',e)
  ec=num(r'Ec = ([\d.]+) ksi',e)
  gc=num(r'G = ([\d.]+) Ec',e)*ec
  beta=num(r'\+ ([\d.]+) h / \(G A\)',e)
  legs,skip=[],[]
  for name,panel in panels.items():
    start=panel['s0']
    finish=panel['s1']
    thickness=panel['thickness_in']
    for right,left in sorted(panel['openings'])+[(finish,None)]:
      require(start<=right<=finish and (left is None or right<left<=finish),'opening interval')
      width=round(right-start,6)
      info=dict(panel=name,line=panel['line'],s0_ft=start,s1_ft=right,width_ft=width)
      if width>=minimum:
        l=12*width
        k=1/((12*h)**3/(3*ec*thickness*l**3/12)+beta*(12*h)/(gc*thickness*l))
        legs.append(dict(**info,k_kip_per_in=k))
      elif width>0:
        skip.append(info)
      start=left

  ply=read('*_survey/*.ply')
  require('format ascii' in ply and 'FEET' in ply and 'property float x\nproperty float y\nproperty float z' in ply,'scan format')
  pts=[tuple(map(float,row.split())) for row in ply.partition('end_header\n')[2].splitlines() if row.strip()]
  require(len(pts)==int(num(r'element vertex (\d+)',ply)) and len(pts)*len(panels)<5000000,'scan size')
  strip=num(r'Points within ([\d.]+) ft',scan)
  scan_top={}
  for name,panel in panels.items():
    line=walls[panel['line']]
    i=int(bool(line['normal'][0]))
    face=line['ends'][0][1-i]
    values=[pt[2] for pt in pts if panel['s0']+.1<pt[i]<panel['s1']-.1 and
            abs(pt[1-i]-face)<strip and pt[2]>h+1]
    require(len(values)>=3,'missing scan coverage')
    scan_top[name]=dict(points=len(values),median_ft=statistics.median(values),ifc_ft=panel['top'])
  discrepancy=max(abs(rec['median_ft']-rec['ifc_ft']) for rec in scan_top.values())
  require(discrepancy<.05,'review surveyed top elevations')

  # Match the structural drawing to the as-built profiles, including voids.
  def inside(poly,x,y):
    return sum(x<a and min(b,d)<y<max(b,d) for (a,b),(c,d) in zip(poly,poly[1:]) if a==c)%2
  dxf=read('*_drawings/structural/*Roof_Framing_Plan*.dxf')
  match(r'\$INSUNITS\s+70\s+2\b',dxf)
  require(num(r'\$NORTHDIRECTION\s+40\s+([\d.-]+)',dxf)==0,'drawing orientation')
  rings,markers,bars,remarks=[],{},[],[]
  grid={'x':{},'y':{}}
  grid_lines,grid_text=[],[]
  for ent in re.split(r'\n *0\n',dxf):
    t=ent.splitlines()
    if not t or t[0] not in ('TEXT','LWPOLYLINE','LINE'):
      continue
    attrs=[(int(k),v) for k,v in zip(t[1::2],t[2::2]) if k.strip().isdigit()]
    d=dict(attrs)
    layer=d.get(8,'')
    if layer.endswith('-GRID'):
      if t[0]=='TEXT':
        grid_text.append((d[1],[float(d[i]) for i in (10,20)]))
      elif t[0]=='LINE':
        grid_lines.append([[float(d[v]) for v in ks] for ks in ((10,20),(11,21))])
      continue
    if t[0]=='LWPOLYLINE' and layer.endswith('-DECK-ZONE'):
      coords2=[float(v) for k,v in attrs if k in (10,20)]
      poly=[list(x) for x in zip(coords2[::2],coords2[1::2])]
      require(len(poly)==int(d[90]) and not any(k==42 and float(v)!=0 for k,v in attrs),'zone outline')
      rings.append(poly+[poly[0]])
    if t[0]=='TEXT':
      if re.fullmatch(r'Z\d+|[A-Z]-[A-Z]\d*',d[1]):
        require(d[1] not in markers,'ambiguous DXF text')
        markers[d[1]]=[float(d[i]) for i in (10,20)]
      elif 'JOIST' in d[1] or 'GIRDER' in d[1]:
        remarks.append(d[1])
    if t[0]=='LINE' and layer.endswith(('-CHORD','-COLL')):
      bars.append([[float(d[v]) for v in ks] for ks in ((10,20),(11,21))])
  require(len(grid_lines)==len(grid_text)>1,'grid annotation count')
  used=set()
  for a,b in grid_lines:
    require((a[0]==b[0])!=(a[1]==b[1]),'grid orientation')
    axis=int(a[1]==b[1])
    family=grid['xy'[axis]]
    near=sorted((min(math.dist(pos,a),math.dist(pos,b)),label) for label,pos in grid_text)
    distance,label=near[0]
    require(distance<min(.10*math.dist(a,b),.75*near[1][0]) and label not in used and
            a[axis] not in family.values(),'ambiguous grid label')
    used.add(label)
    family[label]=a[axis]
  for i,key in enumerate('xy'):
    require(len(grid[key])>1 and min(grid[key].values())==min(pair[i] for pair in outer) and
            max(grid[key].values())==max(pair[i] for pair in outer),'roof grid bounds')
  for ring in [outer]+voids:
    require(ring in rings,'IFC vs drawing mismatch')
    rings.remove(ring)
  zones={}
  areas=Counter()
  for poly in rings:
    zone=one(k for k,(x,y) in markers.items() if k.startswith('Z') and inside(poly,x,y))
    xs,ys=[sorted({xy[i] for xy in poly}) for i in (0,1)]
    require(len(xs)==len(ys)==2 and len(set(map(tuple,poly)))==4 and zone not in zones,'rectangular zone')
    zones[zone]=[xs[0],ys[0],xs[1],ys[1]]
  xs,ys=[sorted({xy[i] for ring in [outer]+voids+rings for xy in ring}) for i in (0,1)]
  require(len(xs)*len(ys)*len(zones)<200000,'zone grid')
  for a,b in zip(xs,xs[1:]):
    for c,d in zip(ys,ys[1:]):
      x,y=(a+b)/2,(c+d)/2
      if inside(outer,x,y) and not any(inside(v,x,y) for v in voids):
        key=one(k for k,(u,v,w,z) in zones.items() if u<x<w and v<y<z)
        areas[key]+=(b-a)*(d-c)
  require(zones.keys()==areas.keys() and abs(sum(areas.values())-net)<.001,'cropped area')
  lines={}
  starts={}
  for a,b in bars:
    mid=[(u+v)/2 for u,v in zip(a,b)]
    near=sorted((math.dist(mid,point),k) for k,point in markers.items() if '-' in k)
    length=math.dist(a,b)
    require(len(near)>1 and near[0][0]<min(.2*length,.8*near[1][0]),'ambiguous line labels')
    key=near[0][1]
    require(key not in lines and (a[0]==b[0])!=(a[1]==b[1]),'bar axis')
    lines[key]=dict(ends=[a,b],length_ft=length)
    wall=key.partition('-')[2]
    if key.startswith('C-'):
      require(wall in walls and sorted(walls[wall]['ends'])==[a,b],'wall local origin or direction')
      starts[wall]=a
  require(starts.keys()==walls.keys() and markers.keys()==zones.keys()|lines.keys(),'unresolved DXF labels')

  cp={}
  for r in csv.DictReader(io.StringIO(read('*_wind/*Cp*azimuth*.csv'))):
    k,band=r['patch_id'].rsplit('-',1)
    key=int(r['azimuth_deg']),k,band
    val=float(r['cp'])
    require(key not in cp and key[0] in azimuths and k in panels and
            (band in bands or band==parapet) and math.isfinite(val),'pressure record')
    cp[key]=val
  require(len(cp)==len(azimuths)*len(panels)*(len(bands)+1),'pressure coverage')
  out={}
  example=[]
  screen=max(panels,key=lambda k:panels[k]["top"])
  for case,az,direction,kind,ex in cases:
    az=int(az)
    angle=math.radians(az)
    wind_xy=[math.sin(angle),math.cos(angle)]
    require(az in azimuths and az%45==0 and 0<=az<360 and
            ('N','NE','E','SE','S','SW','W','NW')[az//45]==direction,'azimuth')
    eccentricity=0 if ex=='-' else float(ex)
    require((kind=='torsional')==bool(eccentricity) and (not eccentricity or az%90==0),'load case')
    multiplier=asd*(factor if eccentricity else 1)
    pressures=Counter()
    for k,r in panels.items():
      for band,(lo,hi) in {**bands,parapet:(h,r['top'])}.items():
        patch=q(hi if band==parapet else h)*cp[az,k,band]
        if not out and k==screen:example.append((k,band,lo,hi,cp[az,k,band],patch))
        pressures[r['line']]+=multiplier*patch*(r['s1']-r['s0'])*(hi-lo)*(lo+hi)/(2*h)
    loads={k:v/walls[k]['length'] for k,v in pressures.items()}
    force=[sum(v*walls[l]['normal'][i] for l,v in pressures.items())/1000 for i in (0,1)]
    cross=[x*wind_xy[1]-y*wind_xy[0] for x,y in outer]
    along=-sum(v*w for v,w in zip(force,wind_xy))
    require(along>0,'resultant wind direction')
    out[case]=dict(azimuth=az,ASD_factor=multiplier,roof_plf_signed_inward=loads,force_xy_kip=force,
        extra_torsion_kip_ft=eccentricity*(max(cross)-min(cross))*along)

  levels=dict(re.findall(r'(L\d+) H = ([\d.]+) ft',e))
  steps={k:float(v) for k,v in levels.items()}
  stations=[float(v) for v in match(r'fractions ([0-9., ]+) of the line',e)[1].split(',')]
  require(steps and all(0<v<1 for v in stations) and stations==sorted(set(stations)),'report stations')
  for size in steps.values():
    require(size>0 and all(abs(pos/size-round(pos/size))<1e-6 for pos in xs+ys),'mesh alignment')
  ns,nw,nb=len(out),len(walls),len(lines)
  counts=dict(DeckZones=len(areas),ChordSchedule=nb,Piers=len(legs),ShearWalls=ns*nw,
              Diaphragm=ns*nw*len(stations),Chords=ns*nb,Drift=ns*2,Convergence=len(steps),Cost=None)
  return dict(patches=example,sources=sha,speed_mph=speed,Kzt=zt,Kd=kd,Ke=ke,benchmark=mark,zg_ft=zg,deck_ft=h,
      pressures_psf={str(z):q(z) for z in sorted({h}|{p['top'] for p in panels.values()})},
      cp_rows=len(cp),rings_ft=[outer]+voids,net_sf=net,wall_lines=walls,panels=panels,scenarios=out,
      roof_rings_match=True,area_sf=dict(areas),zones=zones,lines=lines,span_notes=remarks,grid=grid,
      scan_points=len(pts),scan_top=scan_top,max_scan_top_discrepancy_ft=discrepancy,
      expected_data_rows=counts,stations=stations,Ec_ksi=ec,G_ksi=gc,min_ft=minimum,mesh_ft=steps,
      expected_elements={k:round(net/v**2) for k,v in steps.items()},excluded=skip,piers=legs,
      station_start_ft=starts,limits='Grid +X east, +Y north. Wall ends follow CCW perimeter. '
      'Use chord starts and increasing global X/Y for stations. Wind from north clockwise. '
      'ASD inward-positive roof loads only. No spring reactions or solved diaphragm responses.')
