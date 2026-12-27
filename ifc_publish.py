"""Probe a generated IFC script on the task machine before replacing its stub."""
import base64
import hashlib
import inspect
import posixpath
import shlex
import zlib

import ifc_script
import workflow


def revise(draft, elements, remove, **labels):
  if not isinstance(elements, list) or not isinstance(remove, list):
    raise ValueError("elements and remove must be lists")
  data = {**draft, **labels}
  groups = {r["name"]: r for r in data.get("elements", [])}
  touched = set()
  for name in remove:
    if name not in groups:
      raise ValueError("remove needs each original group name once")
    del groups[name]
    touched.add(name.casefold())
  for row in elements:
    if not isinstance(row, dict):
      raise ValueError("each element must be a record")
    key = ifc_script._text(row.get("name"), 90)
    if key.casefold() in touched:
      raise ValueError("revise each group at most once per call")
    touched.add(key.casefold())
    groups[key] = row
  if len({k.casefold() for k in groups}) != len(groups):
    raise ValueError("use the same capitalisation as the original group")
  return dict(data, elements=list(groups.values()))


def publish(path, payload, digest, original, previous, count, validate):
  import ast
  import base64
  import hashlib
  import json
  import os
  from pathlib import Path
  import secrets
  import stat
  import subprocess
  import sys
  import tempfile
  import zlib

  def check_stub(raw):
    if len(raw) > 4096:
      raise ValueError("existing file is not a short starter stub")
    tree = ast.parse(raw)
    doc = (ast.get_docstring(tree) or "").casefold()
    if ("stub" not in doc or "replace this whole file" not in doc or len(tree.body) != 4):
      raise ValueError("existing script is not a replaceable stub")
    _, module, assignment, stop = tree.body
    if not (isinstance(module, ast.Import) and len(module.names) == 1
            and module.names[0].name == "sys" and module.names[0].asname is None
            and isinstance(assignment, ast.Assign) and len(assignment.targets) == 1
            and isinstance(assignment.targets[0], ast.Name)
            and isinstance(assignment.value, ast.IfExp)
            and isinstance(assignment.value.orelse, ast.Constant)
            and isinstance(assignment.value.orelse.value, str)
            and isinstance(stop, ast.Raise) and stop.cause is None
            and isinstance(stop.exc, ast.Call) and isinstance(stop.exc.func, ast.Name)
            and stop.exc.func.id == "SystemExit" and not stop.exc.keywords
            and len(stop.exc.args) == 1 and isinstance(stop.exc.args[0], ast.Constant)):
      raise ValueError("unrecognised starter structure")
    expr = ast.parse("sys.argv[1] if len(sys.argv) > 1 else ''", mode="eval").body
    expr.orelse = assignment.value.orelse
    if ast.dump(expr) != ast.dump(assignment.value):
      raise ValueError("unrecognised output path assignment")

  def guard():
    expected = previous or original
    try:
      info = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
      if expected:
        raise ValueError("expected script missing")
      return None
    if not expected or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 900000:
      raise ValueError("refusing to replace unrecognised file or link")
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                           dir_fd=folder), "rb") as f:
      current = os.fstat(f.fileno())
      if not os.path.samestat(info, current) or current.st_nlink != 1:
        raise ValueError("destination changed")
      raw = f.read(900001)
    if hashlib.sha256(raw).hexdigest() != expected:
      raise ValueError("existing script changed outside this tool")
    if not previous:
      check_stub(raw)
    return info.st_dev, info.st_ino, info.st_ctime_ns

  def probe():
    import ifcopenshell as ifc
    import ifcopenshell.util.unit
    with tempfile.TemporaryDirectory(dir="/tmp") as scratch:
      script = Path(scratch) / "candidate.py"
      out = Path(scratch) / "scratch model.ifc"
      script.write_bytes(source)
      run = subprocess.run([sys.executable, "-IB", str(script), str(out)], cwd=scratch,
                           capture_output=True, timeout=45)
      if run.returncode:
        raise ValueError("build failed: " + run.stderr.decode(errors="replace")[-480:])
      reopened = ifc.open(str(out))
      if (reopened.schema != "IFC4" or len(reopened.by_type("IfcElement")) != count
          or ifcopenshell.util.unit.calculate_unit_scale(reopened) != .001):
        raise ValueError("check schema, element count and millimetre units")
      if validate:
        import ifcopenshell.validate as rules
        log = rules.json_logger()
        rules.validate(reopened, log, express_rules=True)
        if log.statements:
          raise ValueError("IFC validation: " + str(len(log.statements)) + " issue(s). "
                           + str(log.statements[0].get("message", ""))[:520])

  source = zlib.decompress(base64.b64decode(payload))
  if hashlib.sha256(source).hexdigest() != digest:
    raise ValueError("script digest mismatch")
  directory, name = os.path.split(path)
  flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY

  def locate():
    current = os.open("/", flags)
    try:
      for part in directory.split("/")[1:]:
        new = os.open(part, flags, dir_fd=current)
        os.close(current)
        current = new
      return current
    except BaseException:
      os.close(current)
      raise

  folder = locate()
  try:
    first = guard()
    probe()
    temp = ".draft-" + secrets.token_hex(16)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=folder)
    try:
      with os.fdopen(fd, "wb") as f:
        f.write(source)
        f.flush()
        os.fsync(f.fileno())
      if guard() != first:
        raise ValueError("file changed while checking script")
      parent = locate()
      try:
        if not os.path.samestat(os.fstat(parent), os.fstat(folder)):
          raise ValueError("output directory changed while checking script")
      finally:
        os.close(parent)
      if first is None:
        os.link(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
      else:
        os.replace(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
        temp = None
    finally:
      if temp:
        os.unlink(temp, dir_fd=folder)
  finally:
    os.close(folder)
  print(json.dumps(dict(sha=digest, elements=count, express=validate)))


def command(root, target, model, original, previous, validate):
  if (not workflow._project_dir(root) or posixpath.normpath(root) != root
      or root.startswith("//") or not workflow._safe_name(target)
      or target.count("/") != 1 or target.split("/")[0].casefold() != "output"
      or not target.endswith(".py") or type(validate) is not bool):
    raise ValueError("expected a project output script and boolean validate")
  path = posixpath.join(root, target)
  source = ifc_script.render(model).encode()
  count = sum(r.get("repeat", {}).get("count", 1) for r in model["elements"])
  digest = hashlib.sha256(source).hexdigest()
  payload = base64.b64encode(zlib.compress(source)).decode("ascii")
  params = (path, payload, digest, original, previous, count, validate)
  program = inspect.getsource(publish) + "\ntry:\n  publish" + repr(params) + (
      "\nexcept Exception as exc:\n  raise SystemExit(str(exc)[:800])")
  cmd = "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -IB -c " + shlex.quote(program)
  if len(cmd.encode()) > 90000:
    raise ValueError("script too large for the task shell")
  return cmd, dict(sha=digest, elements=count, express=validate)
