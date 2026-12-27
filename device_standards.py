"""Extract two installation constraints from the guide sections supplied with the job."""


def guide_rules(text):
  import re
  pages=text.replace('\f','\n').replace('\r','\n').upper()
  def clause(title,end):
    candidates=[]
    for h in re.finditer(r'(?m)^[ \t]*'+title+r'[ \t]*$',pages):
      chunk=pages[h.end():h.end()+12000]
      stop=re.search(r'(?m)^[ \t]*[\[\]]*'+end+r'\b',chunk)
      if stop:
        body=' '.join(chunk[:stop.start()].split())
        if body:candidates.append(body)
    return candidates[0] if len(candidates)==1 else ''
  result={}
  if re.search(r'\bUFGS[- ]26[ \t]+20[ \t]+00\b',pages):
    body=clause(r'3\.1\.9\.2[ \t]+PULL BOXES',r'3\.1\.(?:9\.[3-9]|1[0-9])')
    plain=re.sub(r'\[[^][]*]',' ',body)
    if (not re.search(r'\b(?:NOTE|UNLESS|OPTIONAL|ALTERNATE|IN LIEU|INSTEAD)\b',body)
        and len(re.findall(r'\bCOVERS?\b',body))==1 and not re.search(r'[][]',plain)
        and re.search(r'(?:^|\.\s+)PROVIDE BOXES WITH SCREW[- ]FASTENED COVERS\.',plain)):
      result['pull']='screw'
  if re.search(r'\bUFGS[- ]28[ \t]+31[ \t]+76\b',pages):
    body=clause(r'1\.6[ \t]+SYSTEM OPERATION',r'1\.(?:6\.[1-9]|7)')
    prefix=r'COMPONENTS REQUIRING POWER, EXCEPT FOR THE FMCU\(S\) POWER SUPPLY, MUST OPERATE ON '
    supply=re.findall(prefix+r'([1-9]\d{0,2}) VOLTS (DC|AC) UNLESS NOTED OTHERWISE IN THIS SECTION\.',body)
    if len(supply)==1 and body.count('MUST OPERATE ON')==1:
      start=body.find('COMPONENTS REQUIRING POWER,')
      if body[:start].count('[')==body[:start].count(']'):
        result['supply']=' '.join(supply[0])
  return result


def screw_cover(description):
  import re
  desc=' '.join(description.upper().split())
  if not re.search(r'\bPULL\b',desc) or re.search(
      r'\b(?:NO|NOT|WITHOUT|EXCLUDING|OPTIONAL|ALTERNATE|OR|EXCEPT|NON|LESS)\b',desc):
    return False
  return bool(re.search(r'(?:^|, )(?:(?:HINGED|GASKETED) )*SCREW(?:[- ]FASTENED)? COVERS?\.?$',desc))


def applicable(documents,readings):
  import re
  result={}
  specs=' '.join(s.upper() for k,s in documents.items() if k.startswith('spec/'))
  issues=' '.join(s.upper() for k,s in documents.items() if k.startswith(('addenda/','project/')))
  for name,rule,pattern in [
      ('26 20 00','pull',r'\b(?:COVERS?|PULL BOX(?:ES)?|FASTENERS?|3\.1\.9\.2)\b'),
      ('28 31 76','supply',r'\b(?:VOLTS?|VOLTAGE|NOTIFICATION|POWER SUPPLY|VDC|VAC)\b')]:
    value=readings.get('standards/UFGS '+name+'.pdf',{}).get(rule)
    if not value or 'UFGS '+name not in specs or re.search(pattern,issues):continue
    if rule=='pull' and re.search(r'\b(?:HINGED|ALTERNATE|LATCHED)\b.{0,48}\bPULL BOX',specs):continue
    if rule=='supply' and re.search(r'\b\d+\s*V(?:OLTS?)? *(?:DC|AC)\b',specs):continue
    result[rule]=value
  return result
