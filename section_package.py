"""Build a task-order specification from current source records in the project."""
import hashlib
import io
import json
import math
import os
import re
import secrets
import stat
import subprocess
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape


HEADERS = {
    "Sections":"number title basis",
    "Feeders":"feeder route_length_ft sets size raceway_in vd_pct fill_pct ampacity_a",
    "ShortCircuit":"bus voltage_v available_fault_ka specified_rating_ka",
    "Photometric":"space luminaire_type quantity avg_maintained_fc min_fc uniformity lpd_w_ft2",
    "StepLoad":"step loads step_kva_start voltage_dip_pct recovery_s running_kva_before",
    "Register":"req_id document clause requirement value applies_to",
    "Findings":"finding_id document location defect correction",
}


def require(condition,message):
  if not condition:
    raise ValueError(message)


def one(values,description):
  items = list(values)
  require(len(items)==1,"confirm unique "+description)
  return items[0]


def read(fd,name,limit):
  f = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
  with os.fdopen(f,"rb") as source:
    st = os.fstat(f)
    require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 0<st.st_size<=limit,"check "+name)
    data = source.read(limit+1)
    require(len(data)==st.st_size,"changed read")
    return data


def fingerprint(data):
  return hashlib.sha256(data).hexdigest()


def collect():
  files = {}
  total = 0
  valid = re.compile(r"\w[\w .()-]{0,200}$")
  for path,dirs,names,fd in os.fwalk(".",follow_symlinks=False):
    require(path.count("/")<8,"project nesting")
    dirs[:] = sorted(n for n in dirs if valid.fullmatch(n) and not re.search(
        r"^(?:output|tests|verifier|grading|grader|__.*)$|superseded|other_agencies",n,re.I))
    for name in sorted(names):
      if not valid.fullmatch(name):
        continue
      stem,suffix = os.path.splitext(name)
      suffix = suffix.lower()
      if suffix==".pdf":
        if re.search(r"^UFGS|^UFS|^TM_|^UFC_(?!.*(?:[Ee]lectrical|[Ii]nterior))",name):
          continue
      elif suffix not in (".docx",".xlsx",".dxf",".ies",".ifc",".sec") and name!="task.md":
        continue
      key = os.path.relpath(os.path.join(path,name))
      data = read(fd,name,4<<20)
      total += len(data)
      require(len(files)<200 and total<24<<20,"review size")
      files[key] = data
  return files


def office(data):
  file = zipfile.ZipFile(io.BytesIO(data))
  require(len(file.infolist())<240 and sum(x.file_size for x in file.infolist())<16<<20,
          "office document too large")
  for path in file.namelist():
    if path.endswith((".xml",".rels")):
      raw = file.read(path)
      require(b"<!DOCTYPE" not in raw and b"<!ENTITY" not in raw,"review Office declarations")
  return file


def paragraphs(data):
  with office(data) as z:
    document = ET.fromstring(z.read("word/document.xml"))
  return [" ".join("".join(t.text or "" for t in p.findall(".//{*}t")).split())
          for p in document.findall(".//{*}p")]


def load(files):
  from openpyxl import load_workbook
  tables,pdfs = {},{}
  for key,data in files.items():
    if key.lower().endswith(".xlsx"):
      with office(data):
        wb = load_workbook(io.BytesIO(data),read_only=True,data_only=True,keep_links=False)
        tables[key] = {}
        for sheet in wb:
          require((sheet.max_row or 9999)<=3000 and (sheet.max_column or 9999)<=100,"table too large")
          tables[key][sheet.title] = [list(row) for row in sheet.values]
        wb.close()
  log = one((rows for t in tables.values() for rows in t.values()
             if rows and rows[0][:4]==["document","revision","date","status"]),"transmittal log")
  active = [row for row in log[1:] if str(row[3]).lower().startswith("current")]
  for doc,revision,*_ in active:
    current = re.fullmatch(r"Rev\s*([a-z0-9]+)",str(revision),re.I)
    if not current:
      continue
    for label in doc.split(" / "):
      code = label.split()[0].lower()
      choices = [p for p in files if os.path.basename(p).lower().startswith(code+"_")]
      if choices:
        keep = one((p for p in choices if re.search(r"[_ -]rev[_ -]?"+re.escape(current[1])+
                    r"(?=\W|_|$)",os.path.basename(p),re.I)),"current issue of "+code)
        for p in choices:
          if p!=keep:
            del files[p]
            tables.pop(p,None)
  for path,data in files.items():
    if path.lower().endswith(".pdf"):
      output = subprocess.run(["pdftotext","-layout","-enc","UTF-8","-","-"],input=data,
                              capture_output=True,timeout=6,check=True).stdout
      require(len(output)<4<<20,"long PDF")
      pdfs[path] = output.decode("utf-8")
  return pdfs,tables


def scope(files):
  docs = {os.path.basename(k):paragraphs(v) for k,v in files.items() if k.endswith(".docx")}
  source = one((key for key in docs if "scope_of_work" in key.lower()),"scope of work")
  sow = docs[source]
  listing = one((line for line in sow if re.search("deliver, and only deliver",line,re.I)),
                "issued section scope")
  number = r"(\d\d \d\d \d\d(?:\.\d\d(?: \d\d)?)?)"
  clause = listing.split()[0]
  def titles(s):
    pairs = re.findall(number+r" ([A-Z][A-Z0-9(), /&-]+)(?=;|\.|$)",s)
    require(len(dict(pairs))==len(pairs),"conflicting section titles")
    return dict(pairs)
  requested = titles(listing.split(":",1)[1].split(". ",1)[0])
  manual = titles(listing)
  require(requested and set(requested)<=set(manual) and len(requested)<=24,"check requested sections")
  for n,line in enumerate(sow[:-1]):
    if re.fullmatch(number,line):
      manual[line] = sow[n+1]
  reviewers = {sow[i-1]:sow[i+1] for i in range(1,len(sow)-1) if sow[i]=="G"}
  exclude = one((s.split("Not in this project: ",1)[1].split(". ",1)[0].split("; ")
                 for s in sow if "Not in this project: " in s),"equipment exclusions")
  agency = one((m[1] for s in sow if (m:=re.search(
      r"keep only the ([A-Za-z ]+) tailoring options",s,re.I))),"agency tailoring")
  if any("must not require the Contractor to prepare photometric plans" in s for s in sow):
    exclude.extend(["Photometric Plans","Photometric Plan"])
  require(reviewers and len(exclude)<60 and "inch-pound" in "\n".join(sow),"check project format")
  options = dict(agency=agency,manual=manual,exclude=exclude,reviewers=reviewers)
  return docs,source,requested,options,clause


def master(files,number):
  return one((v for k,v in files.items() if os.path.basename(k).upper()==number+".SEC"),
             "guide "+number)


def installation(text):
  first = text.splitlines()[0].strip()
  s = "\n".join(line.strip() for line in text.splitlines()
                if line.strip()!=first and " Page " not in line)
  s = re.sub(r"(?<=\.) (?=\d+\.\d+ [A-Z])","\n",s)
  clauses = {}
  for match in re.finditer(r"(?m)^(\d+\.\d+) (.*(?:\n(?!\d+(?:\.\d+ | [A-Z][A-Za-z -]*$)).*)*)",s):
    paragraph = " ".join(match[2].split())
    require(match[1] not in clauses,"duplicate clause")
    clauses[match[1]] = paragraph
  return clauses

def requirements(docs,source,requested,options,clause,pdfs):
  """Link clauses by subject. Keep project additions separate from guide text."""
  standard = one((k for k in pdfs if "installation_electrical" in k.lower()),"installation standard")
  owner = one((k for k in docs if k.lower().startswith("opr_")),"owner requirements")
  rows,findings = [],[]
  supplied = {n:{"1":[],"2":[],"3":[]} for n in requested}
  subjects = {
      "STUDIES":r"studies|arc flash|coordination study|power system|short.circuit",
      "DISTRIBUTION":r"copper|wiring|panelboard|raceway|feeder|grounding|electrode|ground ring|conductors?|surge protect|transformer|insulation|phase identification|nameplates|metal.clad",
      "SWITCHBOARD":r"switchboard|metering|electric meter|service entrance|main breaker",
      "GENERATOR":r"engine.generator|generator|standby power|sub-base|on-site fuel|diesel|load bank|sound.*dba|emissions|annunciator",
      "TRANSFER":r"transfer switch|bypass.isolation|transfer arrangement",
      "LIGHTING":r"interior light|lighting|luminaire|illuminance|troffer|light sources|dimming",
  }
  def sections(s):
    if re.search("acceptance testing|seismic restraint|operation and maintenance|submittal review",s,re.I):
      return list(requested)
    return [n for n,title in requested.items() if any(
        t in title and re.search(pattern,s,re.I) for t,pattern in subjects.items())]
  def register(doc,key,s,ids,part=None):
    if not ids:
      return
    text = s.split(": ",1)
    req = text[0] if len(text)==2 and len(text[0])<=115 else s.split(". ",1)[0]
    val = text[1] if len(text)==2 and req==text[0] else s
    rows.append([doc,key,req,val,", ".join(ids)])
    if part:
      for n in ids:
        supplied[n][part].append(s)
  def clauses(doc):
    for s in docs[doc]:
      match = re.match(r"^(\d+\.\d+(?:\.\d+)?) (.+)",s)
      if match:
        yield match.groups()

  for key,s in clauses(source):
    if key==clause:
      register(source,key,"Sections required for this task order: "+", ".join(requested),list(requested))
    elif s.startswith("Power system studies."):
      register(source,key,s,sections("power system studies"),"1")
    elif s.startswith("Ratings and delegated design."):
      register(source,key,s,sections(s))
      delegation = s.split(". ")[-1]
      if "delegated design" in delegation:
        for n in supplied:
          supplied[n]["1"].append(delegation)
    elif s.startswith("Operation and maintenance."):
      register(source,key,s,sections(s),"1")
    elif s.startswith(("Photometrics.","Submittal review.","Cross-references.","Format.","Tailoring.")):
      register(source,key,s,list(requested))

  owner_text = dict(clauses(owner))
  for key,s in owner_text.items():
    if s.startswith(("Extended warranties","Training:")):
      line,values = s.split(": ",1)
      for term in values.rstrip(".").split("; "):
        if "lighting pole" in term.lower():
          continue
        ids = sections(term)
        if not ids:
          continue
        entry = line+" for "+term+"."
        register(owner,key,entry,ids,"3" if line=="Training" else "1")
    elif s.startswith("Standby power:"):
      for term in s.split(": ",1)[1].rstrip(".").split("; "):
        register(owner,key,"Standby power: "+term+".",sections(term) or sections("generator"),"2")
    else:
      register(owner,key,s,sections(s),"2")
  owner_by_topic = " ".join(owner_text.values())
  for key,s in installation(pdfs[standard]).items():
    if s.startswith("Exterior lighting"):
      continue
    ids = sections(s.split(". ",1)[0])
    if s.startswith(("Generator performance","On-site fuel:","Fuel:","Sound:","Emissions:","Field test:")):
      ids = sections("generator")
    if not ids:
      continue
    is_study = s.startswith(("Power system studies","Acceptance testing"))
    value = s
    if s.startswith("On-site fuel:"):
      duration = re.search(r"on-site fuel for (\d+) hours",owner_by_topic,re.I)
      base = re.search(r"(\d+) hours",s)
      if duration and base and int(duration[1])>int(base[1]):
        value = s.split(";",1)[0].replace(base[0],duration[1]+" hours")+"."
        findings.append([os.path.basename(standard),key,"Owner requires more fuel storage than installation minimum.",value])
    if s.startswith("Interior light sources:"):
      cct = re.search(r"interior (\d+) K",owner_by_topic,re.I)
      maximum = re.search(r"(\d+) K maximum",s)
      if cct and maximum and int(cct[1])<=int(maximum[1]):
        value = s.replace(maximum[0],cct[1]+" K")
    register(os.path.basename(standard),key,s,ids)
    if len(value)<=520:
      for n in ids:
        supplied[n]["3" if is_study or "test:" in s else "2"].append(value)
    elif s.startswith("Generator performance class"):
      for n in ids:
        supplied[n]["2"].append(s.split(" These limits")[0])
  return supplied,rows,findings


def selections(title,options,criteria):
  """Apply positive material and system choices before numbering the guide."""
  excluded = list(options["exclude"])
  if re.search("copper conductors only",criteria,re.I):
    excluded.extend(["aluminum conductors","copper or aluminum","aluminum or copper",
                     "aluminum wire","aluminum wiring"])
  if re.search("no networked or wireless lighting",criteria,re.I):
    excluded.extend(["networked lighting","wireless lighting","network certification"])
  if "TRANSFER SWITCH" in title and re.search("transfer switches: .*?open transition",criteria,re.I):
    excluded.extend(["closed transition","closed-transition"])
  if "INTERIOR LIGHTING" in title:
    excluded.extend(["exterior wall sconce","parking-lot luminaires","exterior lighting"])
  if "DISTRIBUTION" in title and "door-in-door hinged trim" in criteria:
    excluded.extend(["residential load center","housing unit panelboard"])
  return dict(options,exclude=excluded)


def reconcile(paras,criteria):
  """Match the guide's variable limits to current system-specific requirements."""
  def field(pattern):
    found = set(re.findall(pattern,criteria,re.I))
    return one(found,"governing "+pattern[:25]) if found else None
  experience = field(r"(\d+) years of power system study experience")
  earth = field(r"grounding electrode system resistance: (\d+) ohms")
  warranty = field(r"LED luminaires (\d+) years")
  duration = field(r"on-site fuel for (\d+) hours")
  result = []
  for s in paras:
    if experience and re.search("experience with power system studies",s,re.I):
      s = re.sub(r"\d+ years of experience",experience+" years of experience",s)
    if earth and re.search("grounding system|resistance to solid earth ground",s,re.I):
      s = re.sub(r"\b\d+(?:\.\d+)? ohms\b",earth+" ohms",s,flags=re.I)
    if warranty and "replacement warranty for material, luminaire finish" in s:
      s = re.sub(r"\b(?:[a-z]+|\d+)[- ]year minimum replacement warranty",
                 warranty+"-year minimum replacement warranty",s)
    if duration and "NFPA 110 designation" in s:
      s = s.replace("Class equal to the required on-site runtime in hours","Class "+duration)
    if "singledouble pole" in s:
      s = s.replace("singledouble pole","indicated pole")
    result.append(s)
  return result


def compose(files,studies,render,edits):
  pdfs,tables = load(files)
  docs,source,requested,options,clause = scope(files)
  additions,register,findings = requirements(docs,source,requested,options,clause,pdfs)
  sheets = {"Sections":[[k,t,source+" §"+clause+" — required by this task order"] for k,t in requested.items()]}
  for job in studies:
    result = job(files,pdfs,tables)
    for page in ("Feeders","ShortCircuit","Photometric","StepLoad"):
      if page in result:
        sheets[page] = result[page]
    findings.extend(result.get("Findings",[]))
    for doc,key,req,val,applies in result.get("Register",[]):
      matches = [n for n,title in requested.items() if str(applies) in title]
      register.append([doc,key,req,val,", ".join(matches) if matches else applies])
    for n,title in requested.items():
      for group,topic in (("generator","GENERATOR"),("lighting","INTERIOR LIGHTING")):
        if topic in title:
          additions[n]["2"].extend(result.get(group,[]))
      ratings = result.get("ratings",{})
      if ratings:
        additions[n]["2"].extend(ratings.get(title,[]))
  require(register and findings,"check design findings")
  sheets["Register"] = [[f"R{i:03}",*row] for i,row in enumerate(register,1)]
  sheets["Findings"] = [[f"F{i:03}",*row] for i,row in enumerate(findings,1)]
  for n,part,line in edits:
    require(n in requested and part in ("1","2","3") and isinstance(line,str) and
            0<len(line.strip())<=900 and not re.search(r"[\[\]\x00-\x1f]",line),
            "supply section, part and final unbracketed paragraph")
    additions[n][part].append(line.strip())
  criteria = "\n".join(s for parts in additions.values() for part in parts.values() for s in part)
  documents = {}
  for n,title in requested.items():
    settings = selections(title,options,criteria)
    guide = render(master(files,n),n,title,dict(settings,additions=additions[n]))
    documents[n] = reconcile(guide,criteria)
    require(documents[n] and documents[n][-1].strip()=="-- End of Section --","incomplete "+n)
  return sheets,documents


def bundle(members):
  buf = io.BytesIO()
  with zipfile.ZipFile(buf,"w") as output:
    for key,data in members.items():
      info = zipfile.ZipInfo(key)
      info.compress_type = zipfile.ZIP_DEFLATED
      output.writestr(info,data)
  with zipfile.ZipFile(buf) as check:
    require(not check.testzip() and all(check.read(k)==v for k,v in members.items()),"verify ZIP")
  return buf.getvalue()


def word(lines):
  xml = ['<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>']
  for i,line in enumerate(lines):
    heading = i<2 or re.match(r"^(?:PART [123] |[123]\.\d+ +[A-Z])",line)
    style = "<w:b/>" if heading else ""
    xml.append('<w:p><w:r><w:rPr>'+style+'</w:rPr><w:t xml:space="preserve">'+escape(line)+'</w:t></w:r></w:p>')
  xml.append("</w:body></w:document>")
  parts = {
      "[Content_Types].xml":b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
      "_rels/.rels":b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
      "word/document.xml":"".join(xml).encode()}
  data = bundle(parts)
  require(paragraphs(data)==[" ".join(s.split()) for s in lines],"reopen paragraphs")
  return data


def workbook(sheets,columns_by_sheet=HEADERS):
  from openpyxl import Workbook,load_workbook
  from openpyxl.utils import get_column_letter
  from openpyxl.styles import Font,PatternFill,Alignment
  from datetime import datetime
  book = Workbook()
  book.remove(book.active)
  book.properties.creator = None
  book.properties.created = datetime(2000,1,1)
  for name,columns in columns_by_sheet.items():
    header = columns.split()
    table = book.create_sheet(name)
    rows = sheets[name]
    require(0<len(rows)<=3000,"review "+name)
    seen = set()
    for i,row in enumerate([header]+rows,1):
      key = tuple(row[:2]) if header[:3]==["circuit","set","duct"] else str(row[0])
      require(len(row)==len(header) and key not in seen,"check columns or duplicate ID on "+name)
      seen.add(key)
      for j,value in enumerate(row,1):
        require((isinstance(value,str) and 0<len(value.strip())<=30000) or
                (type(value) in (int,float) and math.isfinite(value)),"check value on "+name+" "+str(i))
        cell = table.cell(i,j,value)
        if isinstance(value,str):
          cell.data_type = "s"
        if i==1:
          cell.font = Font(color="FFFFFF",bold=True)
          cell.fill = PatternFill("solid",fgColor="214664")
        cell.alignment = Alignment(vertical="top",wrap_text=True)
      if i>1 and max(len(str(x)) for x in row)>60:
        table.row_dimensions[i].height = min(390,18*max((len(str(x))//48+1) for x in row))
    for j,h in enumerate(header,1):
      table.column_dimensions[get_column_letter(j)].width = min(64,max(17,2+len(h),max(len(str(r[j-1])) for r in rows)))
    table.freeze_panes = "A2"
    table.auto_filter.ref = table.dimensions
  buf = io.BytesIO()
  book.save(buf)
  with zipfile.ZipFile(buf) as z:
    parts = {key:z.read(key) for key in z.namelist()}
  parts["docProps/core.xml"] = re.sub(rb"(?<=\>)\d{4}-\d\d-\d\dT[\d:]+Z(?=</dcterms:modified>)",
                                      b"2000-01-01T00:00:00Z",parts["docProps/core.xml"])
  data = bundle(parts)
  check = load_workbook(io.BytesIO(data),read_only=True,data_only=True)
  for page in check:
    require(page.max_row==len(sheets[page.title])+1 and
            list(next(page.values))==columns_by_sheet[page.title].split(),"reopen "+page.title)
  check.close()
  return data


def publish(target,data,previous):
  folder,leaf = target.split("/")
  flags = os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
  fd = os.open(folder,flags)
  limit = 4<<20
  try:
    name = ".issue-"+secrets.token_hex(12)
    handle = os.open(name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o644,dir_fd=fd)
    try:
      with os.fdopen(handle,"wb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())
      require(read(fd,name,limit)==data,"incomplete write")
      require(os.path.samestat(os.fstat(fd),os.stat(folder,follow_symlinks=False)),"output directory changed")
      if previous:
        require(fingerprint(read(fd,leaf,limit))==previous,"manual changes to ZIP")
        os.replace(name,leaf,src_dir_fd=fd,dst_dir_fd=fd)
        name = None
      else:
        os.link(name,leaf,src_dir_fd=fd,dst_dir_fd=fd)
    finally:
      if name:
        os.unlink(name,dir_fd=fd)
    require(data==read(fd,leaf,limit),"reopen final archive")
  finally:
    os.close(fd)


def issue(studies,render,brief,root,target,expected,previous,edits):
  import resource
  for which,limit in ((resource.RLIMIT_AS,512<<20),(resource.RLIMIT_CPU,32)):
    soft,hard = resource.getrlimit(which)
    if soft==resource.RLIM_INFINITY or soft>limit:
      resource.setrlimit(which,(limit,hard))
  require(os.getcwd()==root and re.fullmatch(r"output/[\w.-]+\.zip",target),"verify root")
  files = collect()
  def snapshot(records):
    return fingerprint(json.dumps({p:fingerprint(d) for p,d in records.items()},sort_keys=True).encode())
  current = snapshot(files)
  require(fingerprint(files["task.md"])==brief,"changed brief")
  if expected:
    require(current==expected,"project records changed")
  else:
    require(not os.path.lexists(target),"inspect existing submission")
  sheets,docs = compose(files,studies,render,edits)
  report = {"source":current,"rows":{key:len(values) for key,values in sheets.items()},
            "sections":{n:[paragraphs[1],len(paragraphs)] for n,paragraphs in docs.items()},
            "sequence":sheets["StepLoad"],"changes":[str(r[-1])[:190] for r in sheets["Findings"][:10]]}
  if expected:
    parts = {"specs/"+n.replace(" ","")+".docx":word(text) for n,text in docs.items()}
    parts["design_basis.xlsx"] = workbook(sheets)
    data = bundle(parts)
    require(snapshot(collect())==current,"changed during compilation")
    publish(target,data,previous)
    report.update(saved=fingerprint(data),size=len(data))
  print(json.dumps(report,allow_nan=False))
