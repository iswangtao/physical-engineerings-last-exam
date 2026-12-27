"""Prepare and save metric STEP massing proposals for phased campus briefs."""
import base64
import hashlib
import inspect
import json
import posixpath
import re
import shlex
import zlib

import site_layout
import site_rules
import site_step
import workflow


def inputs(root, brief, paths, overview):
  if (not workflow._project_dir(root) or not workflow._safe_name(root[1:])
      or overview["partial"] or len(paths)!=1
      or not all(token in brief.casefold() for token in ("raw step","ifc4","dcd_networks"))):
    return None
  target = paths[0]
  if (not workflow._safe_name(target) or target.count("/")!=1
      or target.split("/")[0] not in ("submission","output")
      or not target.lower().endswith(".ifc")
      or posixpath.join(root,target) not in overview["hashes"]):
    return None
  named = {p for p in re.findall(r"\x60([^\x60\n]+)\x60",brief)
           if p in overview["files"] and workflow._safe_name(p)}
  sources = [p for p in named if p.lower().endswith(".json")]
  contracts = [p for p in named if p.lower().endswith(".md") and "contract" in p.lower()]
  if len(sources)!=1 or len(contracts)!=1 or target not in named:
    return None
  records = [sources[0],contracts[0],target]
  if all(0<overview["files"][p]<=size for p,size in zip(records,(60000,25000,10000))):
    return records


def transact(root, names, expected, payload):
  import base64
  import hashlib
  import json
  import os
  import secrets
  import stat
  import zlib

  flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
  def folder(path):
    current = os.open("/",flags)
    try:
      for part in (root[1:]+"/"+path).split("/")[:-1]:
        child = os.open(part,flags,dir_fd=current)
        os.close(current)
        current = child
      return current
    except BaseException:
      os.close(current)
      raise

  def read(parent,path,limit):
    leaf = path.rsplit("/",1)[-1]
    fd = os.open(leaf,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
    with os.fdopen(fd,"rb") as stream:
      info = os.fstat(fd)
      if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>limit:
        raise ValueError("expected small regular project files without links")
      raw = stream.read(limit+1)
      if len(raw)!=info.st_size:
        raise ValueError("file changed while reading")
      return raw,(info.st_dev,info.st_ino,info.st_ctime_ns)

  def snapshot():
    records, ids = [], []
    for i,(name,limit) in enumerate(zip(names,(60000,25000,100000))):
      parent = folder(name)
      try:
        raw, identity = read(parent,name,limit)
        if expected[i] and expected[i]!=hashlib.sha256(raw).hexdigest():
          raise ValueError("project file changed outside this tool")
        records.append(raw)
        ids.append(identity)
      finally:
        os.close(parent)
    return records,ids

  records,first = snapshot()
  if not payload:
    print(json.dumps([base64.b64encode(zlib.compress(r)).decode("ascii") for r in records]))
    return
  source = zlib.decompress(base64.b64decode(payload))
  parent = folder(names[-1])
  temp = ".site-"+secrets.token_hex(16)
  leaf = names[-1].rsplit("/",1)[-1]
  try:
    fd = os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o644,dir_fd=parent)
    try:
      with os.fdopen(fd,"wb") as stream:
        stream.write(source)
        stream.flush()
        os.fsync(stream.fileno())
      if snapshot()[1]!=first or read(parent,names[-1],100000)[1]!=first[-1]:
        raise ValueError("project changed during write")
      os.replace(temp,leaf,src_dir_fd=parent,dst_dir_fd=parent)
      temp = None
      saved,_ = read(parent,names[-1],100000)
      if source!=saved:
        raise ValueError("check saved STEP file")
    finally:
      if temp:
        os.unlink(temp,dir_fd=parent)
  finally:
    os.close(parent)
  print(json.dumps({"sha":hashlib.sha256(saved).hexdigest(),"bytes":len(saved)}))


def command(root,names,expected,source=None):
  if (not workflow._project_dir(root) or not workflow._safe_name(root[1:])
      or len(names)!=3 or len(expected)!=3 or not all(map(workflow._safe_name,names))
      or (source and (len(source)>100000 or not all(expected)))):
    raise ValueError("check project paths and size")
  payload = base64.b64encode(zlib.compress(source)).decode("ascii") if source else ""
  args = root,names,expected,payload
  code = (inspect.getsource(transact)+"\ntry:\n  transact"+repr(args)
          +"\nexcept Exception as e:\n  raise SystemExit(str(e)[:300])")
  return "python3 -IBS -c "+shlex.quote(code)


def digest(raw):
  return hashlib.sha256(raw).hexdigest()


def unpack(item,limit):
  if not isinstance(item,str) or len(item)>120000:
    raise ValueError("invalid site snapshot")
  dec = zlib.decompressobj()
  raw = dec.decompress(base64.b64decode(item,validate=True),limit+1)
  if not dec.eof or len(raw)>limit:
    raise ValueError("unexpected project record")
  return raw


def records(result,original):
  parts = json.loads(result)
  if not isinstance(parts,list) or len(parts)!=3:
    raise ValueError("missing site records")
  data,contract,starter = raw = [unpack(p,n) for p,n in zip(parts,(60000,25000,10000))]
  if (digest(starter)!=original or not starter.startswith(b"ISO-10303-21;")
      or b"FILE_SCHEMA(('IFC4'))" not in starter or b"IFCBUILDING" in starter.upper()
      or starter.count(b"=IFCSITE(")!=1 or starter.count(b"=IFCPROJECT(")!=1
      or not re.search(rb'"networks"\s*:\s*\[\s*\]',starter)
      or not all(t in contract for t in (b"DCD_Layout",b"DCD_Networks",b"IFC4",b"METRE",
                                         b"IfcBuildingStorey",b"GrossFloorAreaM2"))):
    raise ValueError("verify IFC contract and empty site starter")
  return json.loads(data),list(map(digest,raw))


def design(data,brief,options):
  site = site_rules.read(data,brief,options)
  layout,payload,metrics = site_layout.plan(site)
  source = site_step.render(site_layout.model(site,layout,payload)).encode()
  r = site["limits"]
  lines = [
      "IFC4 site study from the project records (untrusted). One building per program ID. "
      "Later hall counts treated as cumulative. Southern T access, shared services in phase 1. "
      "Rectangular wetland envelopes, centroid sound sources, roof corner sight lines.",
      f"Coverage {metrics['coverage_pct']:.2f}% / {r['coverage_pct']:g}%, "
      f"retention {metrics['pond_m2']:.2f} m2, entrance X {metrics['gate_x']:.2f} m. "
      f"Road width {r['road_width_m']:g}, berm height {r['berm_height_m']:g}, "
      f"floor height {r['floor_height_m']:g} m.",
      "DCD_Layout, metres (bounds, top, storeys):"]
  for name,(box,top,n) in layout.items():
    lines.append(f"{json.dumps(name)} {[round(x,2) for x in box]} {top:g} {n}")
  for phase,values in metrics["phases"].items():
    levels = [round(x,2) for x in values["noise_db"]]
    lines.append(f"Phase {phase}: road {values['road_m']:.2f} m, MV {values['power_m']:.2f} m, "
                 f"cost {values['cost']:.2f} / {values['cap']:g}, "
                 f"receptors {levels} / {r['noise_db']:g} dB(A).")
  return source,"\n".join(lines)
