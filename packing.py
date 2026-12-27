"""Create or refresh a flat ZIP from the named project files."""
import inspect
import json
import re
import shlex
from deliverables import inspect_deliverables, parse_table


def valid_path(value):
  return (isinstance(value, str) and 0 < len(value) <= 512 and
          all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_ +().-]{0,119}", part)
              and not part.endswith((" ", ".")) for part in value.split("/")))


def shell_issue(command, target, plan):
  """Recognize two literal uses that cannot produce the requested layout."""
  if not isinstance(command, str) or len(command) > 2048 or not valid_path(target):
    return ""
  text = command.strip(" \t")
  if re.fullmatch(r"pack_delivery(?:[ \t]+[a-zA-Z0-9_./-]+)?", text):
    return ("pack_delivery is a tool, not a shell program. Call the tool directly "
            "and pass the directory containing the completed files as source.")
  if plan.get("prefixes") or "/" not in target:
    return ""
  folder = target.rpartition("/")[0]
  if not re.fullmatch(r"[A-Za-z0-9_./-]+", target):
    return ""
  # Leave scripts, separate output archives, path stripping and incremental options alone.
  if re.fullmatch(r"zip[ \t]+(?:-[rq0-9]+[ \t]+)?(?:\./)?" + re.escape(target)
                  + r"[ \t]+(?:\./)?" + re.escape(folder) + r"/\*", text):
    return (f"This would store a leading {folder}/ directory in the final ZIP. "
            f"Check the files, then call the pack_delivery tool with source={folder!r} "
            "to put the listed files at the archive root.")
  return ""


def validate(target, names, source):
  if (not valid_path(target) or not target.lower().endswith(".zip")
      or source != "." and not valid_path(source)):
    raise ValueError("use a project-relative source directory and ZIP path")
  if (not isinstance(names, list) or not 1 <= len(names) <= 32
      or any(not valid_path(n) or "/" in n or n.lower().endswith((".zip", ".pem", ".key", ".env"))
             for n in names) or len(set(n.casefold() for n in names)) != len(names)):
    raise ValueError("use distinct filenames at the archive root")


def retry_request(result, target, names, source, member_writes):
  """Remove the internal receipt. Only one missing item may complete this request."""
  message,sep,raw = result.partition("\nPACK_SNAPSHOT ")
  if (not sep or not message.startswith("exit code 1\nZIP unchanged. Checked ")
      or len(raw)>10000 or member_writes is None or not 2<=len(names)<=32
      or source not in (".",target.rpartition("/")[0])):
    return message,None
  try:
    values = json.loads(raw)
  except ValueError:
    return message,None
  if (not isinstance(values,dict) or not values.keys()<set(names) or len(values)!=len(names)-1
      or not all(isinstance(v,str) and re.fullmatch("[0-9a-f]{64}",v) for v in values.values())):
    return message,None
  name, = set(names)-values.keys()
  if ("Missing 1 "+repr([name]) not in message.splitlines() or "\nBlank " in message
      or name in member_writes or any(folder!=source for folder,_ in member_writes.values())):
    return message,None
  return message,(source,name,values)


def build(target, names, source, plan, root_writes=None, member_writes=None, expected=None):
  import json
  from contextlib import redirect_stdout
  import hashlib
  import io
  import os
  import secrets
  import stat
  import zipfile

  limit = 32 << 20
  flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK

  def directory(path, create=False):
    fd = os.open(".", flags | os.O_DIRECTORY)
    try:
      for part in path.split("/") if path and path != "." else []:
        if create:
          try:
            os.mkdir(part, mode=0o755, dir_fd=fd)
          except FileExistsError:
            pass
        child = os.open(part, flags | os.O_DIRECTORY, dir_fd=fd)
        os.close(fd)
        fd = child
      return fd
    except BaseException:
      os.close(fd)
      raise

  def regular(folder, name):
    st = os.stat(name, dir_fd=folder, follow_symlinks=False)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > limit:
      raise ValueError("expected a single regular file up to 32 MiB: " + name)
    fd = os.open(name, flags, dir_fd=folder)
    if not os.path.samestat(st, os.fstat(fd)):
      os.close(fd)
      raise ValueError("file changed during read")
    return os.fdopen(fd, "rb")

  parent, _, leaf = target.rpartition("/")
  recovered = False
  combined = False
  def clear_destination():
    # Competing drafts make automatic completion ambiguous.
    other = parent if source == "." else "."
    checks = [(parent,[leaf])]
    if other and other!=source:
      checks.append((other,names))
    for folder,items in checks:
      try:
        fd = directory(folder)
      except FileNotFoundError:
        continue
      try:
        for item in items:
          try:
            os.stat(item,dir_fd=fd,follow_symlinks=False)
          except FileNotFoundError:
            continue
          return False
      finally:
        os.close(fd)
    return True

  if expected is not None:
    if set(expected)!=set(names) or source not in (".",parent) or not clear_destination():
      raise ValueError("inspect existing destination and member locations before packing")
  if expected is None and root_writes and source == parent and parent and set(root_writes) == set(names):
    # Only a request for an empty destination can refer to the wrong side
    # of the transfer. Never mix files from two possible drafts.
    try:
      fd = directory(source)
    except FileNotFoundError:
      recovered = True
    else:
      try:
        with os.scandir(fd) as entries:
          recovered = next(entries, None) is None
      finally:
        os.close(fd)
    if recovered:
      source = "."
  def incomplete(missing, empty):
    print("ZIP unchanged. Checked", len(names), "required files in", repr(source))
    if missing:
      print("Missing", len(missing), repr(missing))
    if empty:
      print("Blank", len(empty), repr(empty))
    if source != "." and root_writes:
      print("Earlier project-root writes", repr([n for n in names if n in root_writes]))
    print("Check the source directory. Use source='.' for project-root files.")
    print("Read the relevant project records and write the outstanding files before retrying. "
          "For a constraint register, verify the document, clause, value and scope. "
          "Do not invent data or use placeholders. Verify the ZIP before claiming delivery.")
    if (expected is None and not recovered and not empty and len(missing)==1
        and len(names)>1 and source in (".",parent) and clear_destination()):
      print("PACK_SNAPSHOT",json.dumps({k:hashlib.sha256(v).hexdigest() for k,v in files.items()}))
    raise SystemExit(1)

  try:
    src = directory(source)
  except FileNotFoundError:
    print("Source directory unavailable.")
    incomplete(names, [])
  files = {}
  try:
    remaining = limit
    missing, empty = [], []
    for name in names:
      try:
        handle = regular(src, name)
      except FileNotFoundError:
        missing.append(name)
        continue
      with handle as f:
        data = f.read(remaining + 1)
        if len(data) > remaining:
          raise ValueError("package over 32 MiB: " + name)
        remaining -= len(data)
        if not data.strip():
          empty.append(name)
          continue
        if recovered and hashlib.sha256(data).hexdigest() != root_writes[name]:
          raise ValueError("project file changed after write, inspect before packing: " + name)
        files[name] = data
    # Only combine a complete, unique set of full writes for a new ZIP.
    # A complete explicitly chosen directory always takes precedence.
    if (expected is None and missing and not empty and files and parent and source in (".", parent)
        and member_writes and set(member_writes) == set(names)):
      other = parent if source == "." else "."
      if any(member_writes[n][0] != (other if n in missing else source) for n in names):
        incomplete(missing, empty)
      alternate = directory(other)
      try:
        for name in files:
          try:
            os.stat(name, dir_fd=alternate, follow_symlinks=False)
          except FileNotFoundError:
            continue
          raise ValueError("competing member in both directories: " + name)
        for name in missing:
          with regular(alternate, name) as handle:
            data = handle.read(remaining + 1)
          if len(data) > remaining or not data.strip():
            raise ValueError("blank or oversized member: " + name)
          files[name] = data
          remaining -= len(data)
        for name, data in files.items():
          if hashlib.sha256(data).hexdigest() != member_writes[name][1]:
            raise ValueError("member changed after write, inspect before packing: " + name)
        recovered = combined = True
        missing.clear()
      finally:
        os.close(alternate)
    if missing or empty:
      incomplete(missing, empty)
    if expected is not None and any(hashlib.sha256(b).hexdigest()!=expected[n] for n,b in files.items()):
      raise ValueError("files changed after the pack request. Inspect before retrying")
  finally:
    os.close(src)

  dest = directory(parent, create=True)
  tmp = ".pack-" + secrets.token_hex(12) + ".zip"
  try:
    try:
      old = regular(dest, leaf)
    except FileNotFoundError:
      old = None
    if old is not None:
      if recovered or expected is not None:
        old.close()
        raise ValueError("destination changed, inspect before packing")
      with old, zipfile.ZipFile(old) as z:
        prior = os.fstat(old.fileno())
        if (len(z.infolist()) != len(names) or set(z.namelist()) != set(names)
            or sum(m.file_size for m in z.infolist()) > limit
            or any(stat.S_ISLNK(m.external_attr >> 16) for m in z.infolist()) or z.testzip()):
          raise ValueError("existing package differs in layout or integrity, inspect it before replacing")
    fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=dest)
    try:
      with os.fdopen(fd, "w+b") as output:
        with zipfile.ZipFile(output, "w") as z:
          for name in sorted(files):
            z.writestr(zipfile.ZipInfo(name), files[name], compress_type=zipfile.ZIP_DEFLATED)
        output.flush()
        output.seek(0)
        with zipfile.ZipFile(output) as check:
          if check.namelist() != sorted(files) or any(check.read(n) != files[n] for n in names):
            raise ValueError("package verification failed")
      if old is not None or expected is not None:
        staged = os.path.join(parent, tmp)
        report = io.StringIO()
        with redirect_stdout(report):
          failed = inspect_deliverables([staged], plans={staged:plan})
        if failed:
          print(report.getvalue().replace(staged, "proposed ZIP"), end="")
          if expected is None:
            print("Previous archive retained. Check the source files against the brief before repacking.")
          else:
            print("No ZIP created. Fix the source files before packing.")
          raise SystemExit(1)
      if old is not None:
        now = os.stat(leaf, dir_fd=dest, follow_symlinks=False)
        if (not os.path.samestat(prior, now) or prior.st_ctime_ns != now.st_ctime_ns
            or prior.st_size != now.st_size):
          raise ValueError("destination changed while checking the new archive")
        os.replace(tmp, leaf, src_dir_fd=dest, dst_dir_fd=dest)
      else:
        if expected is not None:
          if not clear_destination():
            raise ValueError("destination changed during package review")
          fresh = directory(parent)
          current = directory(source)
          try:
            if not os.path.samestat(os.fstat(fresh),os.fstat(dest)):
              raise ValueError("output directory changed")
            for item,b in files.items():
              with regular(current,item) as h:
                if h.read(len(b)+1)!=b:
                  raise ValueError("source changed during package review")
          finally:
            os.close(current)
            os.close(fresh)
        os.link(tmp, leaf, src_dir_fd=dest, dst_dir_fd=dest, follow_symlinks=False)
    finally:
      try:
        os.unlink(tmp, dir_fd=dest)
      except FileNotFoundError:
        pass
  finally:
    os.close(dest)
  print("Packed and reopened", len(names), "files at", target)
  if combined:
    print("Combined verified writes from the project root and destination for a new ZIP.")
  elif recovered:
    print("The destination had no files. Used the complete, byte-verified set written in the project root.")


def command(target, names, source, plan=None, root_writes=None, member_writes=None, expected=None):
  validate(target, names, source)
  plan = plan or {"required": names}
  if plan.get("required") != names:
    raise ValueError("package list differs from the original plan")
  code = (inspect.getsource(parse_table) + "\n"
          + inspect.getsource(inspect_deliverables) + "\n"
          + inspect.getsource(build)
          + f"\nbuild({target!r}, {names!r}, {source!r}, {plan!a}, {root_writes!a}, {member_writes!a}, {expected!a})\n")
  if len(code.encode())>90000:
    raise ValueError("check this package manually before replacing it")
  return "python3 -IBS -c " + shlex.quote(code)
