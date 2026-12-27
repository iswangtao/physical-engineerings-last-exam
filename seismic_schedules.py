"""Design record and the six coordinated calculation sheets."""


def form(template,g,t,a,z):
  import json
  record=json.loads(template.read_bytes())
  out=record['reported']
  system=z['system']
  cfg=a['systems'][system]
  w=z['weight']
  r=z['response']
  record.update(sfrs=system,design_format=t['format'],diaphragm_method='ASCE 7-22 12.10.1 and 12.10.2',
          seismic_basis=dict(sds=a['sds'],sd1=a['sd1'],site_class=a['site_class'],risk_category=a['category'],
            sdc=a['sdc'],ie=a['ie'],R=cfg['R'],cd=cfg['cd'],omega0_collector=cfg['omega'],T_sec=a['period'],
            cs=cfg['cs'],W_kips=w['weight'],V_kips=w['V'],wall_trib_height_ft=w['trib_ft']),
          as_built_piers=g['as_built_piers'],deck_zones=z['deck'],collector_lines=z['steel'],wall_lines=z['walls'],
          erection_bracing=dict(brace_capacity_kip=t['erc']['brace_kip'],brace_spacing_ft=t['erc']['spacing_ft']))
  differences={}
  def choice(key,value,basis):differences[key]=dict(resolved_value=value,basis=basis)
  choice('risk_category',a['category'],'SDC-02 2 and OBD 1.4 govern over the schematic architectural code block.')
  choice('site_class',a['site_class'],'GEO-2026-071 applies at this location. The older investigation is on the adjacent parcel.')
  choice('spectrum',a['source'],'SDC-02 3 requires the matching location, standard, risk and site class.')
  choice('survey_datum','inside face','Survey control and set-out dimensions govern over the architectural out-to-out note.')
  choice('idealization','envelope','PR-07 and SDC-02 10 require the envelope even where flexible treatment is permitted.')
  for mark,line in g['changes'].items():
    left,right=line['erected']
    choice(mark,f"{line['wall']} {left:g} to {right:g} ft",'RFI-041 and ERL-2026-08 jambs agree with the registered scan.')
  choice('rtu_phase',w['rtu'],'M-601 phase 1 operating kips at present. Include phase 2 only in future cases per OBD 2.2.')
  record['conflicts_resolved']=differences
  cases=r['cases']
  out.update(wpx_kips=w['wpx'],fpx_kips=w['fpx'],wpx_plf=w['line'],ka=w['ka'],
         wall_force_kips={c:x['walls'] for c,x in cases.items()},
         diaphragm_unit_shear_plf={c:dict(max=max(x['zones'].values())) for c,x in cases.items()},
         wall_anchor_force_plf={k:w['anchor'][d['normal']] for k,d in z['panel_details'].items()},
         ax={c:x['ax'] for c,x in cases.items()},governing_family={k:d['governing'] for k,d in z['panel_details'].items()},
         installed_cost_usd=round(z['usd'],2),idealization='envelope')
  out['parapet_transfer_plf'].update(dict.fromkeys(z['walls'],w['parapet_plf']))
  def confirm(example,value):
    if isinstance(example,dict):
      if len(example)==1 and next(iter(example)).startswith('<'):
        if not value:raise ValueError('unfilled section')
        for r in value.values():confirm(next(iter(example.values())),r)
      else:
        if value.keys()!=example.keys():raise ValueError('changed JSON fields')
        for k,r in value.items():confirm(example[k],r)
    elif isinstance(example,list):
      if not value:raise ValueError('missing piers')
      for r in value:confirm(example[0],r)
    elif value is None or (isinstance(value,str) and (not value.strip() or value.startswith('<'))):
      raise ValueError('missing design quantity')
  confirm(json.loads(template.read_bytes()),record)
  json.dumps(record,allow_nan=False)
  return record



def vp_check(dap):
  """Check the implemented signs, stiffness, and joint recovery against the printed strip."""
  import re
  example=dap.split('APPENDIX A - VERIFICATION EXAMPLE VP-1')[-1]
  if 'four 10.0 ft panels' not in example or 'three RPC-40' not in example:
    raise ValueError('review wall benchmark')
  def number(label):
    return float(re.search(label+r' ([\d,.]+) ',example)[1].replace(',',''))
  width=number('four')*12
  thick=number('panels,')
  h=number('cantilever height')*12
  fc=number("f'c =")/1000
  k=number(r'joint spring 3 x')
  unit=stage_a([width]*4,thick,h,fc,3*k)
  free=stage_a([width]*4,thick,h,fc,0.)
  check=[
    ('coupled stiffness',unit['kseg'],'stiffness k_seg',1),
    ('end shear',abs(unit['joint'][0]),r'end joint\), per kip of segment force',4),
    ('centre shear',abs(unit['joint'][1]),r'middle joint\), per kip of segment force',4),
    ('end moment',abs(unit['base_moment'][0]),'base moment of panel 1, per kip of segment force',2),
    ('axial',abs(unit['axial'][0]),'axial force in panel 1, per kip of segment force',4),
    ('isolated stiffness',free['kseg'],'kseg =',1)]
  if any(round(x,n)!=number(label) for _,x,label,n in check):raise ValueError('wall recovery check')
  return {mark:x for mark,x,_,_ in check}


def sheets(g,t,a,z):
  w=z['weight']
  c=a['systems'][z['system']]
  r=z['response']
  walls='SNWE'
  weights=[('Net roof',f"{g['net_sf']:g} sf at {t['roof_psf']:g} psf",w['roof']),
           ('Equipment','M-601 first phase operating weights',w['rtu'])]
  for wall in walls:
    length=g['width_ft'] if wall in 'SN' else g['depth_ft']
    weights.append((wall+' panels',f"{length:g} ft gross at {w['wall_plf']:.4f} plf incl. parapet",length*w['wall_plf']/1000))
  if abs(sum(row[2] for row in weights)-w['weight'])>1.e-6:raise ValueError('effective weight')
  weights.append(('W','One level in service',w['weight']))
  params=[
    ('System',z['system'],'UFC 3-301-01 Table 3-1'),
    ('Risk Category',a['category'],'OBD 1.4 and SDC-02'),
    ('Site Class',a['site_class'],'GEO-2026-071'),
    ('SDS',a['sds'],a['source']),('SD1',a['sd1'],a['source']),('SDC',a['sdc'],a['source']),
    ('Ie',a['ie'],'SDC-02'),('R',c['R'],'UFC Table 3-1'),('Cd',c['cd'],'UFC Table 3-1'),
    ('Collector overstrength',c['omega'],'Bare flexible deck reduction'),
    ('T (s)',a['period'],'0.020 h^0.75, h in ft'),
    ('Cs upper',c['upper'],'SD1 Ie / (T R)'),('Cs lower',c['lower'],'max(0.044 SDS Ie, 0.01)'),
    ('Cs',c['cs'],'ASCE 7-22 §12.8, SDS Ie / R with limits'),
    ('Wall height to roof (ft)',g['deck_ft'],'PC-301 elevations and A-101 Note 2'),
    ('Tributary height (ft)',w['trib_ft'],'Top elevation squared / twice roof elevation'),
    ('W (kips)',w['weight'],'WEIGHTS'),('V (kips)',w['V'],'Cs W'),
    ('Cvx',1.,'One roof level'),('Fx (kips)',w['V'],'Cvx V, ASCE 7-22 §12.8.3'),
    ('Future addition (kips)',w['reserve'],'M-601 phase 2, future cases only'),
    ('Peak displacement (in)',r['shift'],'Semi-rigid envelope with Cd / Ie'),
    ('Displacement limit (in)',a['displacement'],'SDC-02'),
    ('Max. equilibrium residual',r['residual'],'Membrane and perimeter reactions')]
  params.append(('Early installation (in)',r['early']['shift'],'Sensitivity only, plant on fastened deck'))
  params.append(('Early maximum ratio',z['checks']['early installation'],'Same members, anchors and deck'))
  for key,v in a['vp'].items():params.append(('VP-1 '+key,v,'DAP-2 Appendix A, kip and inch units'))
  forces=[(d,w['wpx'][d],c['coeff'],w['fpx'][d],w['span'][d],w['line'][d],
         'Roof, equipment and transverse walls, one level in service') for d in 'XY']
  rows=[]
  for case,spec in t['cases'].items():
    x=r['cases'][case]
    rows.append((case,spec['direction'],*(x['walls'][wall] for wall in walls),x['ax']))
    params.append((case+' displacement (in)',x['shift'],f"{spec['mass']}, {spec['direction']}, sign {spec['sign']:+g}, companion {spec['orthogonal']:.2f}"))
  anchor=[]
  for k in walls:
    d=z['panel_details'][k]['normal']
    q=z['walls'][k]
    mark=q['wall_anchor']
    s=q['wall_anchor_spacing_ft']
    anchor.append((k,w['ka'][d],w['anchor'][d],w['parapet_plf'],mark,s,s*w['anchor'][d]/1000,t['anchors'][mark]['capacity_kip']))
    params.append((k+' base tie demand (kip)',r['ties'][k],'DAP-2 §3, '+q['base_anchor']))
  lines=[]
  for k,mark in z['steel'].items():
    lines.append((k,mark,r['members'][k],'YES' if g['lines'][k]['kind']=='drag' else 'NO',
                  t['steel'][mark]['capacity_kip'] if mark!='C0' else 0.))
  params.append(('Member screen','Gross yield only','Confirm grade, compression and connections'))
  for k,d in z['deck'].items():
    params.append((k+' demand (plf)',r['zones'][k],f"DAP-2 §6.1, {d} capacity {t['deck'][d]['capacity_plf']:g} plf"))
  for k,n in z['quantities'].items():
    params.append((k+' (USD)',n*t['rates'][k],f"PROC-114, {n:g} {t['units'][k].removeprefix('per ')} at USD {t['rates'][k]:,.2f}"))
  params.extend([('Installed (USD)',z['usd'],'PROC-114, reconstructed panels'),
                 ('Ticket count (USD)',z['alternate_usd'],'Panel count sensitivity'),('Cap (USD)',t['cap_usd'],'PROC-114')])
  return dict(WEIGHTS=weights,BASE_SHEAR=params,DIAPHRAGM_FORCES=forces,WALL_FORCES=rows,
              PARAPET_ANCHORAGE=anchor,CHORD_FORCES=lines)
