"""Read the structural schedules, manufacturer limits, span notes and reporting grid."""


def read_tables(root,model):
  import openpyxl,re,subprocess,shutil
  p=root/'project'
  def book(pattern):
    f,=p.glob(pattern)
    return openpyxl.load_workbook(f,data_only=True,read_only=True)
  def pdf(pattern):
    f,=p.glob(pattern)
    if shutil.which('pdftotext'):
      raw=subprocess.check_output(['pdftotext','-layout','-enc','UTF-8','-','-'],input=f.read_bytes(),timeout=10)
      return ' '.join(raw.decode().split())
    import pymupdf as fitz
    with fitz.open(f) as stream:
      return ' '.join(' '.join(page.get_text() for page in stream).split())
  def rows(w):
    yield from list(w.values)[1:]
  def get(text,pattern):
    match=re.search(pattern,text,re.I)
    if not match:raise ValueError('verify record: '+pattern)
    return float(match[1].replace(',','').rstrip('.'))
  def notes(w):
    return ' '.join(str(row[1]) for row in rows(w['Notes']))
  def require(test,why):
    if not test:raise ValueError(why)
  e=pdf('30_structural/EOR*.pdf')
  cn=pdf('70_procurement/*CN*.pdf')
  sch=book('30_structural/*Joist*.xlsx')
  deck=book('70_procurement/*Diaphragm*.xlsx')
  steel=book('70_procurement/*Chord*.xlsx')
  old=book('10_drawings/precast/*Schedule*.xlsx')
  ds,cs=notes(deck),notes(steel)
  omega=get(ds,r'omega_d\s*=\s*([\d.]+)')
  deck_options={}
  for code,_,_,_,v,g,rate in rows(deck.worksheets[0]):
    require(code not in deck_options and min(v,g,rate)>0,'deck data')
    deck_options[code]=dict(g=g,cap=v/omega,cost=rate)
  steel_rate=get(cs,r'\$([\d.]+) per pound')
  steel_options={}
  for code,a,w,ten,comp in rows(steel.worksheets[0]):
    require(code not in steel_options and min(a,w,ten,comp)>0,'bar data')
    steel_options[code]=dict(area=a,weight=w,cost=w*steel_rate,ten=ten,comp=comp)
  framing={}
  for mark,desc,space,_,area,note in rows(sch['Framing']):
    axis=next(a for a in ('east-west','north-south') if a in desc.lower())
    require(axis not in framing and min(space,area)>0 and any(mark.upper() in s.upper() for s in model['span_notes']),'framing mark')
    framing[axis]=dict(mark=mark,space=space,area=area)
  typical=framing['north-south']['space']
  spans=dict.fromkeys(model['area_sf'],typical)
  for line in model['span_notes']:
    match=re.search(r"ZONE (\w+).+DECK SPAN (\d+)'-0",line.upper())
    if match:
      require(match[1] in spans,'bay')
      spans[match[1]]=float(match[2])
  import zipfile,xml.etree.ElementTree as et
  path,=p.glob('*/*OBD*.docx')
  with zipfile.ZipFile(path) as f:
    owner=' '.join(et.fromstring(f.read('word/document.xml')).itertext())
  cap=get(owner,r'not more than (\d+) distinct roof deck types')
  budget=get(owner,r'is capped at \$([\d,]+)')
  typical_span=get(notes(sch),r'spans east-west between joists at (\d+) ft')
  ref=get(ds,r"tabulated for a deck span of (\d+) ft")
  require(ref==typical_span and cap>0 and budget>0,'owner or span')
  special=get(ds,r'For a deck span of (\d+) ft 0 in multiply')
  spans={z:(ref if v==typical else v) for z,v in spans.items()}
  ratio=get(ds,r"multiply the tabulated G' by ([\d.]+)\.")
  require('strength is unchanged' in ds and all(a in (typical,ref,special) for a in spans.values()),'deck adjustment')
  discrepancy=[]
  heights=[]
  for mark,line,start,stop,length,thick,z,opening,notes_old in rows(old['PanelSchedule']):
    rec=model['panels'][mark]
    if rec['openings'] and opening.lower()=='none':discrepancy.append(mark)
    if abs(z-rec['top'])>.2:heights.append(mark)
  levels={k:float(a) for k,a in re.findall(r'\b(L\d+) H = ([\d.]+) ft',e)}
  key,case=re.search(r'change between \w+ and \w+ in the reaction of wall line (\w+) under scenario (\w+)',e).groups()
  level=re.search(r'Level (\w+) is the level at which',e)[1]
  require(len(levels)==3 and level in levels and '2 x 2 Gauss' in e and 'DIAPH-MT 1.0' in e,'mesh')
  return dict(control=e.split("Verification example ")[1].split("10. Chords")[0],type_cap=int(cap),budget=budget,decks=deck_options,steel=steel_options,omega=omega,span=spans,adjustment={z:ratio if a==special else 1. for z,a in spans.items()},
    framing=framing,typical=typical,ref=ref,special=special,ratio=ratio,added=discrepancy,changed=heights,
    Es=get(e,r'Es = ([\d,]+) ksi'),levels=levels,report=level,wall=key,case=case,
    limit=get(e,r'which must not exceed ([\d.]+) %')/100,
    deflection=get(e,r'It must not exceed ([\d.]+) in'),drift_limit=get(e,r'Pier drift must not exceed h / (\d+)'),
    asd=get(e,r'load combination ([\d.]+)W'),concrete=get(e,r'unit weight ([\d.]+) pcf'),
    embed=get(cn,r'One E1 embed develops an allowable stress design in-plane shear of ([\d.]+) kips'),
    spacing=get(cn,r'not more than ([\d.]+) ft 0 in on centre'),min_count=2 if 'minimum of two per panel' in cn else None,
    embed_rate=get(cn,r'\$([\d.,]+) per embed'),base=get(cn,r'([\d.]+) kips per foot of panel length'),
    tie=get(cn,r'uplift capacity of ([\d.]+) kips'),tie_rate=get(cn,r'\$([\d.,]+) per panel served'),steel_rate=steel_rate)
