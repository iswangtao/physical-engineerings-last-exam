"""Bounded reads and single-file commits for a drawing-based estimate."""
import base64
import hashlib
import inspect
import json
import posixpath
import re
import shlex
import zlib

import workflow


def select(root, package, tables, overview, brief):
  if (not workflow._project_dir(root) or not workflow._safe_name(root[1:])
      or not package or overview["partial"] or not all(
          t in brief.casefold() for t in ("device takeoff", "keyed note", "condition",
                                         "(purchase)", "(stock)", "symbol legend"))):
    return
  target, members = package
  if (set(members) != {"takeoff.csv", "locations.csv", "bom.csv", "register.csv", "basis.md"}
      or len(members) != 5 or not re.fullmatch(r"(?:output|submission)/[\w.-]+\.zip", target)
      or not workflow._safe_name(target) or target in overview["files"]
      or posixpath.join(root,target) in overview["hashes"]):
    return
  expected = {
      "takeoff.csv": "type_mark description quantity",
      "locations.csv": "sheet type_mark grid_bay condition count",
      "bom.csv": "line_item description for_type_mark condition quantity unit unit_price extended_price"}
  if any(tables.get(k, {}).get("fields") != v.split() for k,v in expected.items()):
    return
  sources, sheets = {}, {}
  for name,size in sorted(overview["files"].items()):
    if (name in ("task.md","README.md") or re.fullmatch(
        r"(?:drawings|project|criteria|spec|product_data|addenda)/[^/]+\.md", name)):
      if not workflow._safe_name(name) or not 0 < size <= 60000:
        return
      sources[name] = size
    elif name.startswith("drawings/") and name.endswith(".png"):
      m = re.match(r"drawings/([A-Z]{1,3}-\d{2,5})[_ .-]", name)
      if (not m or m[1] in sheets or not workflow._safe_name(name)
          or not 0 < size <= 12<<20):
        return
      sheets[m[1]] = name
  if ("task.md" not in sources or not sheets or len(sheets)>32 or len(sources)>40
      or sum(sources.values())>125000 or sum(overview["files"][p] for p in sheets.values())>100<<20):
    return
  return dict(files=sources, sheets=sheets, target=target, hashes={}, last=None)


def transfer(root, files, drawings, expected, target, previous, payload):
  import base64
  import hashlib
  import io
  import json
  import os
  import secrets
  import stat
  import zipfile
  import zlib
  from contextlib import contextmanager

  @contextmanager
  def folder(path):
    flags = os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW
    directory = os.open("/",flags)
    try:
      for part in (root[1:] + "/" + path).split("/")[:-1]:
        child = os.open(part,flags,dir_fd=directory)
        os.close(directory)
        directory = child
      yield directory
    finally:
      os.close(directory)

  def read(parent,path,limit):
    leaf = path.split("/")[-1]
    with os.fdopen(os.open(leaf,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW,dir_fd=parent),"rb") as f:
      st = os.fstat(f.fileno())
      if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>limit:
        raise ValueError("verify linked or oversized file " + path)
      data = f.read(limit+1)
      if len(data)!=st.st_size:
        raise ValueError("changed during read")
      return data

  sha = lambda b: hashlib.sha256(b).hexdigest()
  records, hashes = {}, {}
  for path in [*files,*drawings]:
    with folder(path) as fd:
      raw = read(fd,path,files.get(path,12<<20))
    hashes[path] = sha(raw)
    if path in files:
      if len(raw)!=files[path]:
        raise ValueError("changed since inventory")
      records[path] = raw.decode("utf-8-sig")
  if not payload:
    raw = json.dumps([records,hashes],ensure_ascii=False).encode()
    print(base64.b64encode(zlib.compress(raw,9)).decode())
    return
  if hashes!=expected:
    raise ValueError("project records changed since the count began")
  archive = base64.b64decode(payload,validate=True)
  with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
    if bundle.testzip() or len(bundle.namelist())!=5:
      raise ValueError("check archive")
  with folder(target) as fd:
    leaf = target.split("/")[-1]
    name = ".bill-"+secrets.token_hex(16)
    handle = os.open(name,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o644,dir_fd=fd)
    try:
      with os.fdopen(handle,"wb") as f:
        f.write(archive)
        f.flush()
        os.fsync(f.fileno())
      if read(fd,name,80000)!=archive:
        raise ValueError("archive write failed")
      with folder(target) as current:
        if not os.path.samestat(os.fstat(fd),os.fstat(current)):
          raise ValueError("output folder changed")
      if previous:
        if sha(read(fd,leaf,80000))!=previous:
          raise ValueError("archive changed outside this tool")
        os.replace(name,leaf,src_dir_fd=fd,dst_dir_fd=fd)
        name = None
      else:
        os.link(name,leaf,src_dir_fd=fd,dst_dir_fd=fd)
    finally:
      if name:
        os.unlink(name,dir_fd=fd)
    if read(fd,leaf,80000)!=archive:
      raise ValueError("inspect saved archive")
  print(sha(archive))


def command(root, project, archive=None):
  names = [*project["files"], *project["sheets"].values(), project["target"]]
  if (not workflow._project_dir(root) or not workflow._safe_name(root[1:])
      or not all(map(workflow._safe_name,names)) or len(set(names))!=len(names)
      or (archive is not None and (not 0 < len(archive)<=80000 or not project["hashes"]))):
    raise ValueError("verify snapshot and archive size")
  args = (root, project["files"], list(project["sheets"].values()), project["hashes"],
          project["target"], project["last"], base64.b64encode(archive or b"").decode())
  code = (inspect.getsource(transfer)+"\ntry:\n  transfer"+repr(args)
          +"\nexcept Exception as e:\n  raise SystemExit(str(e)[:300])")
  cmd = "python3 -IBS -c "+shlex.quote(code)
  if len(cmd.encode())>120000:
    raise ValueError("reduce estimate size")
  return cmd


def load(project, encoded):
  try:
    dec = zlib.decompressobj()
    raw = dec.decompress(base64.b64decode(encoded.strip(),validate=True),180001)
    if not dec.eof or len(raw)>180000:
      raise ValueError("oversized snapshot")
    records, hashes = json.loads(raw)
  except (zlib.error,ValueError,TypeError) as exc:
    raise ValueError("incomplete project snapshot") from exc
  if (not isinstance(records,dict) or not isinstance(hashes,dict)
      or set(records)!=set(project["files"])
      or set(hashes)!=set(records)|set(project["sheets"].values())
      or any(not isinstance(h,str) or not re.fullmatch("[0-9a-f]{64}",h) for h in hashes.values())
      or any(not isinstance(s,str) or hashlib.sha256(s.encode()).hexdigest()!=hashes[p]
             for p,s in records.items())):
    raise ValueError("verify project snapshot and UTF-8 encoding")
  project.update(documents=records, hashes=hashes)
