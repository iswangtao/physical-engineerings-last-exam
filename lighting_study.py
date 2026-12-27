def study(files, pdfs, tables):
  """Reconcile an orthogonal IFC4 model with its scheduled Type C photometry."""
  import bisect, math, re
  from functools import lru_cache

  def check(ok, message):
    if not ok:
      raise ValueError(message)

  def one(items, label):
    data=list(items)
    check(len(data)==1, 'Missing or ambiguous '+label)
    return data[0]

  def number(value):
    try:
      x=float(value)
    except (ValueError,TypeError,OverflowError):
      raise ValueError('Invalid photometric input') from None
    check(math.isfinite(x), 'Nonfinite photometric input')
    return x

  def match(pattern, text):
    m=re.search(pattern,text,re.I)
    check(m, 'Missing lighting evidence for '+pattern[:55])
    return m[1]

  def clean(x):
    return ' '.join(str(x if x is not None else '').split())

  def sheet(columns, path=None):
    for name,book in tables.items():
      if path is not None and name!=path:
        continue
      for rows in book.values():
        if not rows:
          continue
        heads=[clean(s).lower() for s in rows[0]]
        if set(columns)<=set(heads):
          yield name,[dict(zip(heads,row)) for row in rows[1:] if any(clean(x) for x in row)]

  _,log=one(sheet(['document','revision','status']), 'transmittal log')

  def current(keyword):
    row=one((r for r in log if keyword in clean(r['document']).lower()
             and clean(r['status']).lower().startswith('current')),keyword)
    return clean(row['document']),clean(row['revision'])

  def document(title,collection):
    line,rev=current(title)
    doc=one((f.strip() for f in line.split(' / ') if title in f.lower()),title)
    code=doc.split()[0]
    def suitable(path):
      base=path.rsplit('/',1)[-1].lower()
      return (re.match(re.escape(code.lower())+r'(?=[^a-z0-9]|$)',base)
              and (rev=='-' or re.sub(r'\W','',rev.lower()) in re.sub(r'[^a-z0-9]','',base)))
    path=one((p for p in collection if suitable(p)),doc)
    return path,code+(' '+rev if rev!='-' else '')

  pcb_path,pcb=document('photometric calculation basis',pdfs)
  std_path,std=document('installation electrical design standard',pdfs)
  lum_path,lum=document('luminaire schedule',tables)
  fin_path,fin=document('room finish schedule',tables)
  model_line,model_rev=current('coordination model')
  model=match(r'([^\s()]+\.ifc)\b',model_line)
  check(model in files,'Missing current coordination model')
  basis=clean(pdfs[pcb_path])
  standard=pdfs[std_path]
  check(model in basis and all(s in basis.lower() for s in
        ('zonal integration','trapezoidal','bilinear','quadrant symmetry','interreflected',
         'area-weighted','row by row','nearest whole number','sqrt(n x w / d)')),
        'Unconfirmed calculation method or model')
  section=match(r'Section (\d\d \d\d \d\d) requires computer-generated photometric',basis)
  llf=number(match(r'light loss factor used .*? is ([\d.]+\d)',basis))
  margin=number(match(r'margin of error applied .*? is ([\d.]+) percent',basis))/100
  plane=number(match(r'work plane is a horizontal plane ([\d.]+) feet',basis))
  spacing=number(match(r'Grid points are spaced ([\d.]+) (?:foot|feet)',basis))
  offset=number(match(r'first point on each axis is ([\d.]+) (?:foot|feet)',basis))
  check(0<llf<=1 and 0<=margin<1 and spacing>0 and offset>=0 and plane>=0,
        'Invalid work plane parameters')
  target_clause=match(r'(\d+\.\d+)\s+Interior illuminance targets',standard)
  density_clause=match(r'(\d+\.\d+)\s+Interior lighting power density',standard)
  table=standard.split(target_clause+' Interior illuminance targets')[-1].split(density_clause+' Interior lighting power density')[0]
  targets=re.findall(r'(?m)^[ \t]*([A-Za-z][^\n]*?)[ \t]+(\d+(?:\.\d+)?)[ \t]+(\d+(?:\.\d+)?)[ \t]*$',table)
  check(targets,'Missing illuminance table')
  limit=number(match(r'interior lighting power density\b.{0,260}?must not exceed ([\d.]+) watts per square foot',clean(standard)))
  check(limit>0,'Invalid LPD limit')

  def target(name):
    def words(text):
      return set(re.findall('[a-z]+',text.lower()))-{'room','and','area','the'}
    scores=[(len(words(label)&words(name)),label,number(fc),number(u)) for label,fc,u in targets]
    score=max(s[0] for s in scores)
    pool=[s for s in scores if s[0]==score]
    check(score and len({s[2:] for s in pool})==1,'Unknown lighting application '+name)
    return pool[0][1:]

  def schedule(path,key,columns):
    _,rows=one(sheet([key]+columns,path),'lighting schedule')
    data={}
    for row in rows:
      label=clean(row.get(key))
      check(label and label not in data,'Duplicate schedule key')
      data[label]=row
    return data

  finishes=schedule(fin_path,'room no.',['room name','ceiling reflectance','wall reflectance','floor reflectance'])
  types=schedule(lum_path,'type',['description','input watts','photometric file (lm-63)'])

  # STEP argument lists contain tuples and quoted names, including commas.
  def split(text):
    parts=[]
    start=depth=0
    for m in re.finditer(r"'(?:[^']|'')*'|[(),]",text):
      token=m[0]
      if token=='(':
        depth+=1
      elif token==')':
        depth-=1
      elif token==',' and depth==0:
        parts.append(text[start:m.start()].strip())
        start=m.end()
    check(depth==0,'Unbalanced IFC list')
    return parts+[text[start:].strip()]

  def members(s):
    check(s.startswith('(') and s.endswith(')'),'Missing IFC tuple')
    return split(s[1:-1])

  def literal(s):
    check(s.startswith("'") and s.endswith("'"),'Missing IFC name')
    return s[1:-1].replace("''","'")

  data=files[model].decode('utf-8-sig')
  check(re.search(r"FILE_SCHEMA\s*\(\(\s*'IFC4'",data,re.I),'Expected IFC4')
  entities={}
  for m in re.finditer(r"(#\d+)\s*=\s*(IFC\w+)\s*\(((?:[^';]|'(?:[^']|'')*')*)\)\s*;",data,re.I):
    check(m[1] not in entities,'Duplicate IFC entity')
    entities[m[1]]=m[2].upper(),split(m[3])

  def entity(ref,kind):
    check(ref in entities and entities[ref][0]=='IFC'+kind,'Missing IFC '+kind)
    return entities[ref][1]

  def records(kind):
    return ((k,args) for k,(name,args) in entities.items() if name=='IFC'+kind)

  project=one(records('PROJECT'),'IFC project')[1]
  units=members(entity(project[8],'UNITASSIGNMENT')[0])
  length=one((v for k,v in records('SIUNIT') if k in units and v[1]=='.LENGTHUNIT.'),'IFC length unit')
  check(length[3]=='.METRE.' and length[2] in ('.MILLI.','$'),'Unsupported length units')
  factor=(.001 if length[2]=='.MILLI.' else 1.)/.3048

  def vector(ref,kind):
    return tuple(map(number,members(entity(ref,kind)[0])))

  def direction(ref,expected):
    check(ref=='$' or vector(ref,'DIRECTION')==expected,'Rotated model is not supported')

  def origin(ref,dim=3):
    if ref=='$':
      return (0.,)*dim
    p=entity(ref,'AXIS2PLACEMENT'+str(dim)+'D')
    if dim==3:
      direction(p[1],(0.,0.,1.))
    direction(p[-1],(1.,)+(0.,)*(dim-1))
    xyz=vector(p[0],'CARTESIANPOINT')
    check(len(xyz)==dim,'Wrong coordinate dimension')
    return tuple(v*factor for v in xyz)

  def placement(ref):
    seen=set()
    point=(0.,0.,0.)
    while ref!='$':
      check(ref not in seen and len(seen)<64,'Invalid placement chain')
      seen.add(ref)
      ref,axis=entity(ref,'LOCALPLACEMENT')
      point=tuple(a+b for a,b in zip(point,origin(axis)))
    check(seen,'Missing placement')
    return point

  def read_model():
    spaces={}
    for key,sp in records('SPACE'):
      tag=literal(sp[2])
      check(tag not in spaces and tag in finishes,'Unscheduled or duplicate room '+tag)
      reps=members(entity(sp[6],'PRODUCTDEFINITIONSHAPE')[2])
      body=one((entity(k,'SHAPEREPRESENTATION') for k in reps
                if entity(k,'SHAPEREPRESENTATION')[1].lower()=="'body'"),'space body')
      solid=entity(one(members(body[3]),'space solid'),'EXTRUDEDAREASOLID')
      shape=entity(solid[0],'RECTANGLEPROFILEDEF')
      direction(solid[2],(0.,0.,1.))
      w,d,h=[round(number(v)*factor,9) for v in (shape[3],shape[4],solid[3])]
      check(min(w,d,h)>0,'Invalid room extents')
      x,y,z=placement(sp[5])
      u,v,r=origin(solid[1])
      dx,dy=origin(shape[2],2)
      spaces[tag]=(x+u+dx-w/2,y+v+dy-d/2,z+r,w,d,h,[])
    check(spaces and set(spaces)==set(finishes),'Incomplete coordination model or finish schedule')
    mapping={}
    for _,rel in records('RELDEFINESBYTYPE'):
      if entities.get(rel[5],('',))[0]!='IFCLIGHTFIXTURETYPE':
        continue
      typ=entity(rel[5],'LIGHTFIXTURETYPE')
      props=[entity(k,'PROPERTYSINGLEVALUE') for p in members(typ[5])
             for k in members(entity(p,'PROPERTYSET')[4]) if entities[k][0]=='IFCPROPERTYSINGLEVALUE']
      refs=[literal(p[2].split('(',1)[1][:-1]) for p in props if p[0].lower()=="'reference'"]
      mark=one(refs,'luminaire type reference') if refs else literal(typ[7])
      for ref in members(rel[4]):
        check(ref not in mapping,'Ambiguous fixture type')
        mapping[ref]=mark
    for ref,lamp in records('LIGHTFIXTURE'):
      mark=mapping.get(ref)
      if mark is None:
        mark=literal(lamp[7])
      check(mark in types,'Unscheduled luminaire '+mark)
      x,y,z=placement(lamp[5])
      room=one((item for item in spaces.values() if item[0]<x<item[0]+item[3]
                and item[1]<y<item[1]+item[4] and item[2]<z<=item[2]+item[5]+1e-6),
               'fixture space '+ref)
      room[-1].append((mark,round(x-room[0],8),round(y-room[1],8),round(z-room[2],8)))
    return spaces

  @lru_cache(None)
  def photometry(mark):
    record=types[mark]
    path=clean(record['photometric file (lm-63)'])
    watts=number(record['input watts'])
    check(path in files and watts>0,'Missing photometry '+mark)
    text=files[path].decode('ascii')
    check(text.strip().startswith('IESNA:LM-63-'),'Expected LM-63')
    chunks=re.split(r'(?im)^\s*TILT\s*=\s*NONE\s*$',text)
    check(len(chunks)==2,'Unsupported photometric tilt')
    values=[number(s) for s in chunks[1].replace(',',' ').split()]
    check(len(values)>=13 and values[2]==values[10]==1 and values[5]==1 and values[12]==watts,
          'Unconfirmed Type C luminaire data '+mark)
    nv,nh=map(int,values[3:5])
    check(nv==values[3] and nh==values[4] and 2<=nv<=256 and 1<=nh<=128
          and len(values)==13+nv+nh+nv*nh,'Invalid LM-63 dimensions')
    vert=values[13:13+nv]
    horiz=values[13+nv:13+nv+nh]
    check(vert[0]==horiz[0]==0 and vert[-1]==90 and (nh==1 or horiz[-1]==90)
          and all(a<b for seq in (vert,horiz) for a,b in zip(seq,seq[1:])),
          'Expected increasing quadrant angles')
    start=13+nv+nh
    check(min(values[start:])>=0,'Negative candela')
    cd=[values[start+i*nv:start+(i+1)*nv] for i in range(nh)]
    avg=[row[0] if nh==1 else sum((a+b)*(d-c)/2 for a,b,c,d in
         zip(row,row[1:],horiz,horiz[1:]))/(horiz[-1]-horiz[0]) for row in zip(*cd)]
    cosines=[math.cos(math.radians(t)) for t in vert]
    flux=math.pi*sum((a-b)*(u+v) for a,b,u,v in zip(cosines,cosines[1:],avg,avg[1:]))
    check(math.isfinite(flux) and flux>0,'Invalid integrated lumens')

    def intensity(theta,phi):
      if theta>=90:
        return 0.
      j=bisect.bisect_right(vert,theta)-1
      f=(theta-vert[j])/(vert[j+1]-vert[j])
      if nh==1:
        return (1-f)*cd[0][j]+f*cd[0][j+1]
      i=min(nh-2,bisect.bisect_right(horiz,phi)-1)
      g=(phi-horiz[i])/(horiz[i+1]-horiz[i])
      return ((1-g)*((1-f)*cd[i][j]+f*cd[i][j+1])
              +g*((1-f)*cd[i+1][j]+f*cd[i+1][j+1]))
    return watts,flux,intensity

  @lru_cache(100000)
  def direct(mark,h,x,y):
    d=math.hypot(x,y,h)
    theta=math.degrees(math.atan2(math.hypot(x,y),h))
    phi=math.degrees(math.atan2(y,x))
    return photometry(mark)[2](theta,phi)*h/(d*d*d)

  def axis(extent):
    count=max(1,math.floor((extent-2*offset)/spacing+1e-9)+1)
    check(count<=10000 and offset<=extent,'Invalid room grid')
    return [offset+i*spacing for i in range(count)]

  def calculate(space,tag,quantity):
    x,y,z,w,d,height,lamps=space
    mark=lamps[0][0]
    watts,flux,_=photometry(mark)
    h=lamps[0][3]-plane
    check(h>0,'Luminaire below the work plane')
    if quantity==len(lamps):
      positions=[(x,y) for _,x,y,_ in lamps]
    else:
      cols=max(1,min(quantity,math.floor(math.sqrt(quantity*w/d)+.5)))
      rows=(quantity+cols-1)//cols
      positions=[(w*(i%cols+.5)/cols,d*(i//cols+.5)/rows) for i in range(quantity)]
    gx,gy=axis(w),axis(d)
    check(len(gx)*len(gy)*quantity<=3000000,'Excessive grid size')
    points=[llf*sum(direct(mark,h,abs(x-a),abs(y-b)) for a,b in positions)
            for x in gx for y in gy]
    mean=math.fsum(points)/len(points)
    area=w*d
    wall=2*height*(w+d)
    total=2*area+wall
    c,s,f=[number(finishes[tag][k+' reflectance']) for k in ('ceiling','wall','floor')]
    check(0<=min(c,s,f)<=max(c,s,f)<=1,'Invalid schedule reflectance')
    rho=(area*(c+f)+wall*s)/total
    check(rho<1,'Invalid weighted reflectance')
    indirect=rho/(1-rho)*max(0,quantity*flux*llf-mean*area)/total
    avg,minimum=mean+indirect,min(points)+indirect
    check(minimum>0 and math.isfinite(avg),'Invalid grid illuminance')
    return [tag,mark,quantity,avg,minimum,avg/minimum,quantity*watts/area]

  try:
    spaces=read_model()
    readings={}
    limits={}
    rows={}
    register=[]
    findings=[]
    model_name=model.rsplit('/',1)[-1]+' '+model_rev
    area=sum(w*d for _,_,_,w,d,_,_ in spaces.values())

    def add(doc,clause,requirement,value):
      register.append([doc,clause,requirement,value,section])

    def adequate(row):
      label,fc,ratio=limits[row[0]]
      return row[3]>=fc*(1-margin) and row[5]<=ratio*(1+margin)

    def density(items):
      return sum(row[2]*photometry(row[1])[0] for row in items.values())/area

    def revise(tag):
      original=readings[tag]
      n=original[2]
      for quantity in range(1,max(4*n+1,65)):
        row=original if quantity==n else calculate(spaces[tag],tag,quantity)
        if adequate(row):
          return row
      raise ValueError('No feasible photometric layout for '+tag)

    for tag,space in sorted(spaces.items()):
      lamps=space[-1]
      check(lamps and len({(l[0],l[3]) for l in lamps})==1,
            'Mixed or missing fixture types or heights in '+tag)
      limits[tag]=target(clean(finishes[tag]['room name']))
      original=readings[tag]=calculate(space,tag,len(lamps))
      rows[tag]=original if adequate(original) else revise(tag)
    if density(rows)>limit:
      # Save load in the rooms with the largest reductions in connected power first.
      reductions=[]
      for tag,row in rows.items():
        if row is readings[tag] and row[2]>1:
          trial=revise(tag)
          savings=(row[2]-trial[2])*photometry(row[1])[0]
          if savings>0:
            reductions.append((savings,tag,trial))
      for _,tag,row in sorted(reductions,reverse=True):
        rows[tag]=row
        if density(rows)<=limit:
          break
    lpd=density(rows)
    check(lpd<=limit,'No compliant whole-building LPD')
    if density(readings)>limit:
      findings.append([model_name,'Interior lighting, all spaces',
          f'Connected LPD {density(readings):.6f} W/ft² exceeds {limit:g} W/ft².',
          f'Revise layouts as scheduled for {lpd:.6f} W/ft².'])
    changes=[]
    for tag,old in readings.items():
      new=rows[tag]
      if old is new:
        continue
      label,fc,uniformity=limits[tag]
      issue=[]
      if old[3]<fc*(1-margin):
        issue.append(f'{old[3]:.3f} fc maintained average below {fc*(1-margin):g} fc')
      if old[5]>uniformity*(1+margin):
        issue.append(f'{old[5]:.3f} average/minimum exceeds {uniformity*(1+margin):g}')
      defect=', '.join(issue) if issue else 'Reduce demand to meet whole-building LPD'
      w,d=spaces[tag][3:5]
      n=new[2]
      cols=max(1,min(n,math.floor(math.sqrt(n*w/d)+.5)))
      detail=f'{n} type {new[1]} luminaires in room {tag} on a {cols}-column, {(n+cols-1)//cols}-row grid'
      changes.append('Install '+detail+'.')
      findings.append([model_name,'Space '+tag+' '+clean(finishes[tag]['room name']),
          f'{old[2]} type {old[1]} luminaires. {defect}.',
          f'Provide {detail} per {pcb} at the original height. Result {new[3]:.3f} fc average, {new[4]:.3f} fc minimum and {new[5]:.3f} average/minimum.'])
    for label,fc,uniformity in sorted(set(limits.values())):
      add(std,target_clause,label+' maintained illuminance and uniformity',
          f'Minimum average {fc:g} fc, maximum average/minimum {uniformity:g}.')
    add(std,density_clause,'Whole-building interior lighting power density',
        f'Maximum {limit:g} W/ft². Design {lpd:.6f} W/ft² over {area:g} ft².')
    add(pcb,'Governing criteria','Maintained illuminance acceptance',
        f'LED light loss factor {llf:g}, margin {100*margin:g}% on each illuminance and uniformity target.')
    add(pcb,'Calculation grid and work plane','Full floor area grid',
        f'{plane:g} ft above floor, {spacing:g} ft spacing, {offset:g} ft from first wall on each axis.')
    add(lum,'Photometric file and input watts','Use scheduled photometry and input power',
        'Integrate LM-63 candela data for emitted flux. Use scheduled watts for connected LPD.')
    add(fin,'Room finish schedule','Interreflected light','Use area-weighted scheduled ceiling, wall and floor reflectances.')
    add(model_name,'IfcSpace and IfcLightFixture','Fixture layout',
        f'Keep modeled locations for unchanged quantities. Use {pcb} re-layout rule for changes.')
    lighting=[f'Provide interior lighting in accordance with {lum} and the coordinated fixture layout, subject to the revisions listed in the design basis. Maintain a whole-building interior lighting power density not exceeding {limit:g} W/ft².',
              f'Meet the maintained illuminance and uniformity targets of {std} paragraph {target_clause}. The design uses a light loss factor of {llf:g} and a {spacing:g} ft grid at {plane:g} ft above finished floor.']
    if changes:
      lighting.extend(changes)
      lighting.append('Keep the indicated mounting heights. Locate luminaires at cell centers in equal divisions of the entire space. Fill each row along the model X axis from the room origin before proceeding to the next row.')
    return {'Photometric':[[*row[:3],*(round(x,7) for x in row[3:])] for row in rows.values()],
            'Findings':findings,'Register':register,'lighting':lighting}
  except (IndexError,KeyError,TypeError,ArithmeticError) as error:
    raise ValueError('Inconsistent lighting or geometry data') from error
