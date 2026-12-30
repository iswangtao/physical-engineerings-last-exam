"""Precast segment condensation, roof membrane and force envelopes."""


def stage_a(lengths, thickness, height, fc_ksi, joint_k, solid=1.0, force=1.0):
    """DAP-2 §3. One segment with a common roof displacement, kip and inch units.

    lengths has one clear width per panel. thickness, fc_ksi and solid can be
    scalars or per-panel vectors. joint_k is already the connector count times
    the stiffness per connector, scalar or one value per interior joint. Take
    height to the diaphragm. Unit force gives response coefficients.

    base_moment follows the VP-1 printed value. moment_static uses work-
    conjugate end actions. See the recovery equations below for their signs.
    """
    import numpy as np

    width = np.asarray(lengths, dtype=float)
    if width.ndim != 1 or not width.size or not np.isfinite(width).all() or (width <= 0).any():
        raise ValueError("lengths must contain positive finite panel widths in inches")
    n = width.size

    def vector(arg, size, name, allow_zero=False):
        a = np.asarray(arg, dtype=float)
        if a.shape not in ((), (size,)) or not np.isfinite(a).all():
            raise ValueError(f"expected a finite scalar or {size} values for {name}")
        if (a < 0).any() or (not allow_zero and (a == 0).any()):
            raise ValueError(f"invalid {name}")
        return np.broadcast_to(a, (size,))

    if np.ndim(height) or np.ndim(force):
        raise ValueError("use one height and one resultant for the segment")
    h, load = float(height), float(force)
    if h <= 0 or not np.isfinite([h, load]).all():
        raise ValueError("expected positive height and finite resultant")
    t = vector(thickness, n, "thickness")
    fc = vector(fc_ksi, n, "fc_ksi")
    alpha = vector(solid, n, "solid")
    if (alpha > 1).any():
        raise ValueError("the solid fraction cannot exceed one")
    springs = vector(joint_k, n-1, "joint_k", allow_zero=True)

    # Flexure and shear include the spandrel reduction. EA remains gross.
    elastic = 57000 * np.sqrt(1000 * fc) / 1000
    area = width * t
    ei = elastic * (0.50 * area * width**2 / 12) * alpha
    g_av = (elastic / 2.4) * (5 * area / 6) * alpha
    kvv = elastic * area / h
    fuu = h**3 / (3 * ei) + h / g_av
    fur = h**2 / (2 * ei)
    frr = h / ei
    det = fuu * frr - fur**2
    kuu, kur, krr = frr / det, -fur / det, fuu / det

    # Internal order [all v, all theta]. Each row of B is one edge slip.
    B = np.zeros((n-1, 2*n))
    j = np.arange(n-1)
    B[j, j], B[j, j+1] = 1, -1
    B[j, n+j], B[j, n+j+1] = width[:-1]/2, width[1:]/2
    internal = np.diag(np.r_[kvv, krr]) + B.T @ (springs[:, None] * B)
    coupling = np.r_[np.zeros(n), kur]
    # Condense the internal coordinates at u = 1 after diagonal scaling.
    scale = 1 / np.sqrt(np.diag(internal))
    normalized = internal * scale[:, None] * scale[None, :]
    unit = -scale * np.linalg.solve(normalized, scale * coupling)
    kseg = kuu.sum() + coupling @ unit
    if not np.isfinite(kseg) or kseg <= 0:
        raise ValueError("check segment conditioning and units")
    u = load / kseg
    state = unit * u
    v, theta = state[:n], state[n:]
    slip = B @ state
    joint = springs * slip
    shear = kuu * u + kur * theta
    torque = kur * u + krr * theta
    axial = kvv * v
    # With q positive in the stated slip direction, N_i = q_left - q_right.
    # The signed restoring torque opposes the positive top rotation.
    base_moment = h * shear - torque
    moment_static = h * shear + torque
    tie = np.abs(base_moment) / (0.8 * width) + np.abs(axial)
    x = np.cumsum(width) - width/2
    couple = x @ axial
    residual = np.r_[axial, torque] + B.T @ joint
    closure = {
        "force": float(shear.sum() - load),
        "axial": float(axial.sum()),
        "moment_static": float(moment_static.sum() + couple - h * load),
        "moment_vp": float(base_moment.sum() - couple - h * load),
        "node_axial_max": float(np.max(np.abs(residual[:n]))),
        "node_torque_max": float(np.max(np.abs(residual[n:]))),
        "work": float(u * (shear.sum() - load) + v @ axial + theta @ torque + slip @ joint),
    }
    if not np.isfinite([u, *closure.values()]).all():
        raise ValueError("non-finite wall response")
    return dict(kseg=float(kseg), u=float(u), v=v.tolist(), theta=theta.tolist(),
                slip=slip.tolist(), joint=joint.tolist(), shear=shear.tolist(),
                torque=torque.tolist(), axial=axial.tolist(), base_moment=base_moment.tolist(),
                moment_static=moment_static.tolist(), tie=tie.tolist(), closure=closure)


def geometry_grid(g,stop):
  import numpy as np
  def finite(value):
    try: number=float(value)
    except (TypeError,ValueError): raise ValueError('geometry coordinate') from None
    if not np.isfinite(number): raise ValueError('geometry coordinate')
    return number
  def corners(ring,label):
    if not isinstance(ring,(list,tuple)) or len(ring)<5: raise ValueError(label+' ring')
    pts=[(finite(p[0]),finite(p[1])) for p in ring if isinstance(p,(list,tuple)) and len(p)>=2]
    if len(pts)!=len(ring): raise ValueError(label+' ring')
    if abs(pts[0][0]-pts[-1][0])>1e-6 or abs(pts[0][1]-pts[-1][1])>1e-6:
      raise ValueError(label+' ring is not closed')
    body=pts[:-1]
    if len(body)!=4 or len(set(body))!=4: raise ValueError('nonrectangular '+label)
    xs=sorted({p[0] for p in body}); ys=sorted({p[1] for p in body})
    if len(xs)!=2 or len(ys)!=2 or set(body)!={(x,y) for x in xs for y in ys}:
      raise ValueError('nonrectangular '+label)
    for a,b in zip(body,body[1:]+body[:1]):
      if abs(a[0]-b[0])>1e-6 and abs(a[1]-b[1])>1e-6:
        raise ValueError('nonrectangular '+label)
    if not (xs[0]<xs[1] and ys[0]<ys[1]): raise ValueError('degenerate '+label)
    return xs[0],ys[0],xs[1],ys[1]
  h=finite(g['mesh_ft'])
  if h<=0: raise ValueError('mesh size')
  N=int(round(stop/h))
  M=int(round(g['depth_ft']/h))
  if abs(N*h-stop)>1e-6 or abs(M*h-g['depth_ft'])>1e-6 or not 0<N*M<6000:
    raise ValueError('mesh extents')
  rings=g.get('rings_ft')
  if not isinstance(rings,(list,tuple)) or not rings: raise ValueError('missing outer ring')
  outer=corners(rings[0],'outer')
  if any(abs(a-b)>1e-6 for a,b in zip(outer,(0.0,0.0,float(stop),float(g['depth_ft'])))):
    raise ValueError('outer ring does not match mesh extents')
  holes=[]
  for index,ring in enumerate(rings[1:],1):
    l,b,r,t=corners(ring,'opening %d'%index)
    if not (outer[0]-1e-6<=l and r<=outer[2]+1e-6 and outer[1]-1e-6<=b and t<=outer[3]+1e-6):
      raise ValueError('opening outside outer ring')
    for l2,b2,r2,t2 in holes:
      if max(l,l2)<min(r,r2)-1e-9 and max(b,b2)<min(t,t2)-1e-9:
        raise ValueError('overlapping openings')
    holes.append((l,b,r,t))
  zones={}
  for name,rect in g.get('zones',{}).items():
    if not isinstance(rect,(list,tuple)) or len(rect)!=4: raise ValueError('zone rectangle')
    l,b,r,t=map(finite,rect)
    if not (l<r and b<t): raise ValueError('degenerate zone')
    if not (outer[0]-1e-6<=l and r<=outer[2]+1e-6 and outer[1]-1e-6<=b and t<=outer[3]+1e-6):
      raise ValueError('zone outside outer ring')
    zones[name]=(l,b,r,t)
  if not zones: raise ValueError('missing zones')
  cells=[];zone=[]
  for j in range(M):
    for i in range(N):
      x,y=(i+.5)*h,(j+.5)*h
      if any(l<x<r and b<y<t for l,b,r,t in holes):continue
      found=[z for z,(l,b,r,t) in zones.items() if l<=x<r and b<=y<t]
      if len(found)!=1: raise ValueError('cell zone coverage')
      cells.append((i,j))
      zone.append(found[0])
  nodes=sorted({(i+a,j+b) for i,j in cells for a,b in ((0,0),(1,0),(1,1),(0,1))})
  runs={}
  for k,r in g.get('lines',{}).items():
    ends=r.get('ends') if isinstance(r,dict) else None
    if not isinstance(ends,(list,tuple)) or len(ends)!=2:
      raise ValueError('bar endpoints')
    try:
      pts=[(finite(p[0]),finite(p[1])) for p in ends]
    except (TypeError,IndexError):
      raise ValueError('bar endpoints') from None
    (x,y),(u,v)=sorted(pts)
    if (abs(x-u)<=1e-9)==(abs(y-v)<=1e-9):raise ValueError('bar orientation')
    values=(x,y,min(u,stop),v)
    if r.get('kind')!='opening' and any(abs(w/h-round(w/h))>1e-6 for w in (x,y,u,v)):
      raise ValueError('off-grid member')
    i,j,m,n=[int(round(w/h)) for w in values]
    if x>stop:runs[k]=[]
    elif abs(y-v)<=1e-9:runs[k]=[((q,j),(q+1,j)) for q in range(i,m)]
    else:runs[k]=[((i,q),(i,q+1)) for q in range(j,n)]
    if any(p not in nodes for seg in runs[k] for p in seg):raise ValueError('member intersects excluded cell')
  return dict(cells=cells,runs=runs,zones=np.array(zone),h=h,nodes=nodes,span=[stop,M*h])


def panel_supports(g,t,site,frame,joints):
  import numpy as np
  h=frame['h']
  springs=[];segments={};groups={}
  for wall,line in g['wall_lines'].items():
    axis='XY'.index(line['axis'])
    face=line['ends'][0][1-axis]
    groups[wall]=[]
    if face>frame['span'][1-axis]:continue
    stock,n=joints[wall]
    rate=n*t['joints'][stock]['k_kip_in'] if n else 0.
    for j,s in enumerate(g['segments'][wall]):
      start=s['start'];stop=min(start+s['length'],frame['span'][axis])
      if stop<=start:continue
      lengths=[];fractions=[]
      for panel in s['panels']:
        width=min(stop-panel['start'],panel['length'])
        if width<=0:continue
        lengths.append(width*12)
        fractions.append(panel['solid_fraction'])
      if not lengths or abs(sum(lengths)/12-(stop-start))>1e-6:raise ValueError('panel gap')
      unit=stage_a(lengths,g['thickness_in'],g['deck_ft']*12,site['fc'],rate,solid=fractions)
      active=len(springs)
      for node in frame['nodes']:
        if node[1-axis]*h!=face:continue
        coord=node[axis]*h
        share=min(stop,coord+h/2)-max(start,coord-h/2)
        if share>0:springs.append((node,axis,unit['kseg']*share/(stop-start)))
      if abs(sum(r[2] for r in springs[active:])-unit['kseg'])>1e-6:raise ValueError('segment discretisation')
      key=(wall,j)
      groups[wall].append(key)
      segments[key]=dict(start=start,stop=stop,unit=unit,section=slice(active,len(springs)))
  return dict(groups=groups,segments=segments,springs=springs)


def inertia(g,t,a,system,frame,mass_case,axis):
  import numpy as np
  h=frame['h']
  nodes=frame['nodes']
  span=frame['span']
  w=weights(g,t,a,system)
  partial=mass_case in ('erection','early')
  lumped=np.zeros(len(nodes))
  index={p:i for i,p in enumerate(nodes)}
  for i,j in frame['cells']:
    for di,dj in ((0,0),(1,0),(0,1),(1,1)):lumped[index[i+di,j+dj]]+=h*h*t['roof_psf']/4000
  if not partial or mass_case=='early':
    for record in t['rtu'].values():
      if partial and (int(record['phase'])>1 or record['x_ft']>span[0]):continue
      if mass_case=='base' and int(record['phase'])>1:continue
      x,y=record['x_ft']/h,record['y_ft']/h
      shape=np.array([max(0.,1-abs(i-x))*max(0.,1-abs(j-y)) for i,j in nodes])
      if shape.sum()<=0:raise ValueError('unsupported RTU')
      lumped+=shape/shape.sum()*record['weight_lb']/1000
  direct={}
  cfg=a['systems'][system]
  factor=t['erc']['factor'] if partial else 1.
  # Parallel walls feed their own supports. Only cross walls deliver inertia to the deck.
  for wall,line in g['wall_lines'].items():
    direction='XY'.index(line['axis'])
    face=line['ends'][0][1-direction]
    direct[wall]=0.
    if face>span[1-direction]:continue
    if direction==axis:
      direct[wall]=span[axis]*w['wall_plf']/1000*factor*cfg['cs']
      continue
    for i,node in enumerate(nodes):
      if node[axis]*h==face:
        segment=h*.5 if node[direction]*h in (0.,span[direction]) else h
        lumped[i]+=segment*w['wall_plf']/1000
  if not partial:
    total=w['wpx']['XY'[axis]]+(w['reserve'] if mass_case=='future' else 0.)
    if abs(lumped.sum()-total)>.0001:raise ValueError('roof mass mismatch')
  coords=np.array(nodes)*h
  lateral=lumped*factor*cfg['coeff']
  f=np.zeros_like(coords,dtype=float)
  f[:,axis]=lateral
  moment=a['ecc']*span[1-axis]*lateral.sum()
  rot=torque(coords,lumped,[moment])[:,:,0]
  return dict(axis=axis,mass=mass_case,plan_load=f,direct=direct,rot=rot,tonnage=lumped,
              moment=moment,applied=float(lateral.sum()),centre=np.average(coords,axis=0,weights=lumped))


def field(g,t,a,frame,legs,deck,steel,loads,rigid=False):
  import numpy as np
  rods=[];runs={}
  for tag,segments in frame['runs'].items():
    start=len(rods)
    if steel[tag]!='C0':
      ea=a['E']*t['steel'][steel[tag]]['area_in2']
      rods.extend((n,m,ea) for n,m in segments)
    runs[tag]=slice(start,len(rods))
  h=frame['h']
  def rhs(coords,conn,idx):
    if not np.array_equal(coords,h*np.asarray(frame['nodes'])):raise ValueError('node order')
    return np.stack(loads,axis=2)
  d=a['membrane']
  mat=np.array([[d,d,t['deck'][deck[z]]['g_kip_in']] for z in frame['zones']])
  ans=diaphragm(frame['cells'],h,mat*(1.e7 if rigid else 1.),rods,legs['springs'],len(loads),rhs)
  reaction=ans['reaction']
  if rigid:
    # Large membrane stiffness loses digits in rigid translation and rotation.
    # Correct only those three modes using virtual work at the spring seats.
    # Rigid motion leaves the membrane strains and bar extensions unchanged.
    coords=ans['coords']
    f=ans['loaded']
    length=max(frame['span'])
    x,y=(coords/length).T
    load=np.vstack([f.sum(axis=0),x@f[:,1,:]-y@f[:,0,:]])
    mode=[];rates=[]
    for (i,j),axis,k in legs['springs']:
      mode.append([1-axis,axis,h*(i if axis else -j)/length])
      rates.append(k)
    mode=np.asarray(mode)
    weighted=mode*np.asarray(rates)[:,None]
    diff=load-mode.T@reaction
    change=weighted@np.linalg.solve(mode.T@weighted,diff)
    scale=np.maximum(1.,np.abs(f).sum(axis=(0,1)))
    if np.max(abs(change)/scale)>2.e-6:raise ValueError('rigid equilibrium correction')
    reaction=reaction+change
    if np.max(abs(load-mode.T@reaction)/scale)>1.e-11:raise ValueError('rigid equilibrium')
  zero=np.zeros(len(loads))
  forces={k:reaction[s['section']].sum(axis=0) for k,s in legs['segments'].items()}
  reaction_line={wall:sum((forces[k] for k in group),zero.copy()) for wall,group in legs['groups'].items()}
  stiffness={wall:sum(legs['segments'][k]['unit']['kseg'] for k in group) for wall,group in legs['groups'].items()}
  drift={k:abs(v/stiffness[k]) if stiffness[k]>0 else zero.copy() for k,v in reaction_line.items()}
  peak={}
  cell=np.asarray(frame['cells'])
  for z in g['zones']:
    take=np.flatnonzero(frame['zones']==z)
    peak[z]=zero.copy()
    for i in (0,1):
      for coord in np.unique(cell[take,i]):
        ch=take[cell[take,i]==coord]
        peak[z]=np.maximum(peak[z],abs(ans['shear'][ch]).mean(axis=0))
  axial={k:abs(ans['axial'][s]).max(axis=0,initial=0.) for k,s in runs.items()}
  return dict(force=forces,walls=reaction_line,drift=drift,zones=peak,members=axial,
              absolute=abs(ans['disp']).max(axis=0),relative=abs(ans['relative']).max(axis=0),residual=ans['error'])


def beam(g,frame,legs,load):
  import numpy as np
  i=load['axis']
  j=1-i
  h=frame['h']
  length=frame['span'][j]
  force=load['plan_load'][:,i]
  loc=np.asarray(frame['nodes'])[:,j]*h
  walls={k:0. for k in g['wall_lines']}
  active=sorted((r['ends'][0][j],k) for k,r in g['wall_lines'].items() if r['axis']=='XY'[i] and legs['groups'][k])
  if len(active)==2:
    if (active[0][0],active[1][0])!=(0.,length):raise ValueError('beam supports')
    walls[active[-1][1]]=float(force@loc/length)
  elif len(active)!=1 or active[0][0]!=0:raise ValueError('erection load path')
  reaction=load['applied']-walls[active[-1][1]]
  walls[active[0][1]]=reaction
  segments={}
  for k,group in legs['groups'].items():
    den=sum(legs['segments'][q]['stop']-legs['segments'][q]['start'] for q in group)
    for q in group:
      seg=legs['segments'][q]
      segments[q]=walls[k]*(seg['stop']-seg['start'])/den
  zones=dict.fromkeys(g['zones'],0.)
  members=dict.fromkeys(g['lines'],0.)
  cells=np.asarray(frame['cells'])
  for n in range(round(length/h)):
    stripe=np.flatnonzero(cells[:,j]==n)
    depth=h*len(stripe)
    if not depth:raise ValueError('empty diaphragm section')
    # Apply tributary loads at mesh nodes. Interpolate beam actions between successive node rows.
    f=force[loc<=n*h]
    shear=abs(reaction-f.sum())/depth
    moment=max(abs(reaction*x-f@(x-loc[loc<=n*h])) for x in (n*h,(n+1)*h))
    if len(active)==1:
      # Free end at the edge of the fastened portion of the deck.
      moment=max(abs(force@np.maximum(loc-x,0.)) for x in (n*h,(n+1)*h))
    for k in set(frame['zones'][stripe]):zones[k]=max(zones[k],float(shear)*1000)
    for k,r in g['lines'].items():
      a,b=sorted(r['ends'])
      if not frame['runs'][k]:continue
      if r['kind']=='drag':
        if a[j]==b[j] and a[j] in (n*h,(n+1)*h):
          # Take the shear crossing a full opening to one jamb.
          gap=max((g['openings'][q]['length'] for q in r['opening_marks']),default=0.)
          members[k]=max(members[k],float(gap*shear))
      elif a[j]<(n+1)*h and b[j]>n*h and a[i]==b[i]:
        members[k]=max(members[k],float(moment/depth))
  return dict(walls=walls,force=segments,zones=zones,members=members)


def envelope(g,t,a,system,deck,steel,joints):
  import numpy as np
  options=a['systems'][system]
  amp=options['cd']/a['ie']
  all_cases={}
  joint_max={k:0. for k in g['wall_lines']}
  tie_max=joint_max.copy()
  extra_tie=joint_max.copy()
  extra_joint=joint_max.copy()
  extra={}
  residual=0.
  def orthogonal(ref):
    axis,sign,mass=ref
    return 1-axis,sign,mass
  for partial in [False,True]:
    refs={}
    specs={}
    for case,cfg in t['cases'].items():
      if (cfg['stage']=='erection')!=partial:continue
      ref=('XY'.index(cfg['direction']),cfg['sign'],cfg['mass'])
      refs[ref]=None
      if cfg['orthogonal']:refs[orthogonal(ref)]=None
      specs[case,False]=ref
      if partial:
        early=(*ref[:2],'early')
        refs[early]=None
        if cfg['orthogonal']:refs[orthogonal(early)]=None
        specs[case,True]=early
    if not refs:continue
    frame=geometry_grid(g,t['erc']['x_ft'] if partial else g['width_ft'])
    legs=panel_supports(g,t,a,frame,joints)
    inputs=[]
    for axis,sign,mass in refs:
      load=inertia(g,t,a,system,frame,mass,axis)
      inputs.extend([load['plan_load'],sign*load['rot']])
      refs[axis,sign,mass]=load
    rigid=field(g,t,a,frame,legs,deck,steel,inputs,rigid=True)
    load_cases=[]
    for n,(key,x) in enumerate(refs.items()):
      i,sign,mass=key
      moves=[]
      for k,line in g['wall_lines'].items():
        if not legs['groups'][k] or line['axis']!='XY'[i]:continue
        stiffness=sum(legs['segments'][p]['unit']['kseg'] for p in legs['groups'][k])
        f=rigid['walls'][k][2*n:2*n+2]
        moves.append(abs(f.sum())/stiffness)
      if not moves or sum(moves)<=0:raise ValueError('rigid movement')
      ax=float(np.clip((max(moves)/(1.2*np.mean(moves)))**2,1,3))
      x['ax']=ax
      load_cases.append(x['plan_load']+ax*sign*x['rot'])
    sr=field(g,t,a,frame,legs,deck,steel,load_cases)
    residual=max(residual,sr['residual'],rigid['residual'])
    # Rigid torque may be amplified. Recover section means from the combined field.
    rigid_full=field(g,t,a,frame,legs,deck,steel,load_cases,rigid=True)
    residual=max(residual,rigid_full['residual'])
    pure={}
    for n,(key,x) in enumerate(refs.items()):
      flexible=beam(g,frame,legs,x)
      direct=x['direct']
      result=dict(ax=x['ax'],shift=float(amp*sr['absolute'][:,n].max()),
                  drift={k:float(amp*v[n]) for k,v in sr['drift'].items()})
      for label in ('force','walls','members','zones'):
        data={}
        for k,f in flexible[label].items():
          q=0.
          if label=='walls':q=direct[k]
          if label=='force':
            seg=legs['segments'][k]
            wall=k[0]
            width=sum(legs['segments'][s]['stop']-legs['segments'][s]['start'] for s in legs['groups'][wall])
            q=direct[wall]*(seg['stop']-seg['start'])/width
          data[k]=float(max(abs(q+f),abs(q+sr[label][k][n]),abs(q+rigid_full[label][k][n])))
        result[label]=data
      pure[key]=result
    for (case,early),key in specs.items():
      row=t['cases'][case]
      x=pure[key]
      factor=row['orthogonal']
      y=pure[orthogonal(key)] if factor else x
      combined=dict(ax=x['ax'],shift=x['shift']+factor*y['shift'])
      for label in ('drift','force','walls','members','zones'):
        combined[label]={k:value+factor*y[label][k] for k,value in x[label].items()}
      for k,r in g['lines'].items():
        if r['kind']=='drag':combined['members'][k]*=options['omega']
      for k,value in combined['force'].items():
        wall=k[0]
        unit=legs['segments'][k]['unit']
        jm,tm=(extra_joint,extra_tie) if early else (joint_max,tie_max)
        jm[wall]=max(jm[wall],max(map(abs,unit['joint']),default=0.)*value)
        tm[wall]=max(tm[wall],max(unit['tie'])*value)
      if early:extra[case]=combined
      else:all_cases[case]=combined
  if set(all_cases)!=set(t['cases']):raise ValueError('case coverage')
  if not extra:raise ValueError('check construction cases')
  health=dict(ties=extra_tie,joints=extra_joint,shift=max(x['shift'] for x in extra.values()))
  for label in ('drift','zones','members'):
    health[label]={k:max(v[label][k] for v in extra.values()) for k in next(iter(extra.values()))[label]}
  def maximum(label,where=None):
    retain=[v[label] for c,v in all_cases.items() if where is None or t['cases'][c]['direction']==where]
    return {k:max(x[k] for x in retain) for k in retain[0]}
  views={axis:{m:maximum(m,axis) for m in ('zones','members','walls')} for axis in 'XY'}
  return dict(cases=all_cases,early=health,joints=joint_max,ties=tie_max,views=views,residual=residual,
              shift=max(x['shift'] for x in all_cases.values()),
              **{k:maximum(k) for k in ('members','zones','drift','walls')})
