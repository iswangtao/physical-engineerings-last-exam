"""Read a bounded page of project records inside the task container."""

import inspect
import shlex


def build_command(
    path: str, query: str = "", start: int = 1, limit: int = 25
) -> str:
  """Build a read-only command. The offset counts matching records from one."""
  if not isinstance(path, str) or not path or len(path) > 4096:
    raise ValueError("path must be a nonempty string of at most 4096 characters")
  if not isinstance(query, str) or len(query) > 512:
    raise ValueError("query must be a string of at most 512 characters")
  args = (str(path), str(query), max(1, int(start)), min(100, max(1, int(limit))))
  return _command(args)


def overview_command(destinations: list[str]) -> str:
  """Request a bounded, machine-readable inventory before the first action."""
  return _command((".", "", 1, 38, destinations[:8]))


def _command(args):
  # Larger shell heredocs can require a writable temporary directory.
  program = inspect.getsource(_read_records) + f"\nraise SystemExit(_read_records(*{args!a}))"
  return "python3 -IBS -c " + shlex.quote(program)


def _read_records(path, query, start, limit, destinations=None):
  """Self-contained task-side reader. Use only the standard library and Poppler."""
  import csv
  import os
  from pathlib import Path
  import posixpath
  import resource
  import shutil
  import subprocess
  from xml.etree import ElementTree as ET
  import zipfile

  def cap(key, maximum):
    soft, hard = resource.getrlimit(key)
    if soft == resource.RLIM_INFINITY or soft > maximum:
      resource.setrlimit(key, (maximum, hard))

  cap(resource.RLIMIT_AS, 512 << 20)
  cap(resource.RLIMIT_CPU, 15)
  root = Path.cwd().resolve()
  blocked = {"tests", "verifier", "grader", "grading", "__pycache__"}

  def visible(name):
    return not name.startswith(".") and name.casefold() not in blocked

  def check_path():
    target = Path(path).resolve()
    if root == Path("/"):
      roots = (Path("/filesystem"), Path("/app/files"), Path("/workspace"))
    else:
      roots = (root,)
    for base in roots:
      if target == base or base in target.parents:
        if all(visible(part) for part in target.relative_to(base).parts):
          return target
    raise ValueError("choose a project file or directory within the task workdir")

  def inventory(folder):
    seen = 0
    for dirname, dirs, files in os.walk(folder):
      parent = Path(dirname)
      dirs[:] = sorted(
          n for n in dirs if visible(n) and not (parent / n).is_symlink()
      )
      seen += len(dirs) + len(files)
      if seen > 10000:
        raise ValueError("large directory, choose a narrower path")
      for name in sorted(files):
        item = parent / name
        if visible(name) and not item.is_symlink() and item.is_file():
          yield str(item.relative_to(folder)), f"{item.stat().st_size} bytes"

  def overview(folder):
    import hashlib
    import json
    items, hashes, previews = {}, {}, {}
    # Only explicit output paths inside the project can be starter files.
    for name in destinations:
      item = Path(name)
      if (not item.is_absolute() or folder not in item.parents
          or not all(visible(p) for p in item.relative_to(folder).parts)
          or item.resolve() != item or not item.is_file() or item.stat().st_size > 8 << 20):
        continue
      data = item.read_bytes()
      hashes[name] = hashlib.sha256(data).hexdigest()
      if item.suffix.lower() in (".py", ".csv", ".json", ".md", ".txt"):
        previews[name] = data[:1000].decode("utf-8", "replace")
    partial = False
    for label, size in inventory(folder):
      if len(items) >= limit or len(label) > 512 or sum(map(len, items)) + len(label) > 4500:
        partial = True
        break
      items[label] = int(size.split()[0])
    print(json.dumps(dict(files=items, partial=partial, hashes=hashes, previews=previews)))

  def xml(archive, name):
    if archive.getinfo(name).file_size > 32 << 20:
      raise ValueError(f"{name} exceeds 32 MiB, use a streaming reader")
    data = archive.read(name)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
      raise ValueError("unsupported XML declarations")
    return ET.fromstring(data)

  def runs(element):
    return "".join(node.text or "" for node in element.findall(".//{*}t"))

  def paragraphs(archive):
    body = xml(archive, "word/document.xml").find("{*}body")
    paragraph = table = 0
    for item in body:
      name = item.tag.split("}")[-1]
      if name == "p":
        paragraph += 1
        yield f"paragraph {paragraph}", runs(item)
      elif name == "tbl":
        table += 1
        for i, row in enumerate(item.findall("{*}tr"), 1):
          cells = [
              " ".join(runs(p) for p in cell.findall(".//{*}p"))
              for cell in row.findall("{*}tc")
          ]
          yield f"table {table} row {i}", " | ".join(cells)

  def spreadsheet(archive):
    book = xml(archive, "xl/workbook.xml")
    rels = xml(archive, "xl/_rels/workbook.xml.rels")
    paths = {
        rel.get("Id"): posixpath.normpath(
            posixpath.join("xl", rel.get("Target", ""))
        ).lstrip("/")
        for rel in rels if rel.get("TargetMode") != "External"
    }
    strings = []
    if "xl/sharedStrings.xml" in archive.namelist():
      strings = [runs(si) for si in xml(archive, "xl/sharedStrings.xml")]
    for sheet in book.findall(".//{*}sheet"):
      rid = next((v for k, v in sheet.items() if k.endswith("}id")), None)
      if rid not in paths or not paths[rid].startswith("xl/worksheets/"):
        continue
      label = sheet.get("name")
      page = xml(archive, paths[rid])
      for i, row in enumerate(page.iterfind(".//{*}sheetData/{*}row"), 1):
        parts = []
        for cell in row.findall("{*}c"):
          value = cell.findtext("{*}v", "")
          kind = cell.get("t")
          if kind == "s" and value:
            value = strings[int(value)]
          elif kind == "inlineStr":
            value = runs(cell)
          formula = cell.findtext("{*}f")
          if formula:
            value = f"={formula}" + (f" [cache {value}]" if value else "")
          if value:
            parts.append(f"{cell.get('r', '?')}:{value}")
        yield f"{label} row {row.get('r', i)}", " | ".join(parts)
      del page

  def pdf(file):
    if not shutil.which("pdftotext"):
      raise ValueError("pdftotext unavailable, try the task PDF tools")
    cmd = ["pdftotext", "-layout", "-enc", "UTF-8", str(file), "-"]
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as proc:
      try:
        data = proc.stdout.read((8 << 20) + 1)
        if len(data) > 8 << 20:
          raise ValueError("PDF text exceeds 8 MiB, select pages with pdftotext")
        if proc.wait(timeout=2):
          raise ValueError("PDF text extraction failed")
      finally:
        if proc.poll() is None:
          proc.kill()
    if not data.strip():
      raise ValueError("no PDF text layer, inspect rendered pages or use OCR")
    for page, text in enumerate(data.decode("utf8", "replace").split("\f"), 1):
      for n, line in enumerate(text.splitlines(), 1):
        yield f"page {page} line {n}", line

  def records(file):
    if file.is_dir():
      yield from inventory(file)
      return
    if not file.is_file():
      raise ValueError("file missing, inspect the parent directory")
    if file.stat().st_size > 96 << 20:
      raise ValueError("file exceeds 96 MiB, read a subset with bash")
    ext = file.suffix.lower()
    if ext == ".pdf":
      yield from pdf(file)
    elif ext in (".docx", ".xlsx", ".xlsm", ".zip"):
      with zipfile.ZipFile(file) as archive:
        if ext == ".docx":
          yield from paragraphs(archive)
        elif ext in (".xlsx", ".xlsm"):
          yield from spreadsheet(archive)
        else:
          for member in archive.infolist():
            if not member.is_dir():
              yield member.filename, f"{member.file_size} bytes"
    else:
      with file.open("rb") as stream:
        if b"\0" in stream.read(8192):
          raise ValueError("binary data, use a format-specific tool")
      with file.open(encoding="utf-8-sig", errors="replace", newline="") as f:
        if ext in (".csv", ".tsv"):
          rows = csv.reader(f, delimiter="\t" if ext == ".tsv" else ",")
          for i, row in enumerate(rows, 1):
            yield f"row {i}", " | ".join(row)
        else:
          for i, line in enumerate(f, 1):
            yield f"line {i}", line

  try:
    target = check_path()
    if destinations is not None:
      overview(target)
      return 0
    needle = " ".join(query.casefold().split())
    matched = shown = used = 0
    print(f"Source {str(target)!r}")
    for index, (label, text) in enumerate(records(target), 1):
      if index > 200000:
        raise ValueError("record scan exceeded 200000 entries, narrow the input")
      if not text.strip():
        continue
      line = " ".join(f"{label}: {text}".split())
      hit = line.casefold().find(needle)
      if hit < 0:
        continue
      matched += 1
      if matched < start:
        continue
      if len(line) > 900:
        left = max(0, hit - 120)
        line = (
            (line[:100] + " … " if left else "")
            + line[left:left + 900]
            + (" …" if left + 900 < len(line) else "")
        )
      if shown >= limit or used + len(line) > 12000:
        print(f"[more matches, continue with start={matched}]")
        break
      print(line)
      shown += 1
      used += len(line) + 1
    if not shown:
      print(f"[no records on this page, {matched} total matches]")
  except Exception as exc:
    print(f"error: {type(exc).__name__}: {str(exc)[:300]}")
    return 1
  return 0
