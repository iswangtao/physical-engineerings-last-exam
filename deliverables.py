"""Read-only structural checks executed inside the task container."""

import inspect
import posixpath
import shlex


def binary_hint(path: str) -> str:
  """Explain how to create a binary file without writing text over it."""
  ext = posixpath.splitext(path)[1].lower()
  for extensions, method in (
      (".docx .docm .doc .odt", "a document MCP tool or python-docx"),
      (".xlsx .xlsm .xls .ods", "a spreadsheet MCP tool or openpyxl"),
      (".pptx .pptm .ppt .odp", "a presentation MCP tool or python-pptx"),
      (".zip .ifczip", "Python zipfile with explicit member paths"),
      (".gz .tgz .tar .bz2 .xz", "the appropriate Python archive library"),
      (".pdf", "a PDF exporter or reportlab"),
      (".png .jpg .jpeg .gif .tif .tiff .webp", "an image exporter or Pillow"),
      (".dwg .rvt .skp", "a compatible CAD exporter"),
  ):
    if ext in extensions.split():
      return (
          f"{ext} is a binary format. Use {method} if available in the task "
          "environment. Run code with bash and reopen the result to verify it."
      )
  return ""


def inspect_deliverables(paths, originals=None, plans=None):
  """Check named paths without executing code or extracting archive members."""
  import csv
  import hashlib
  import io
  import json
  import os
  from pathlib import Path
  import re
  import resource
  import stat
  import xml.etree.ElementTree as ET
  import zipfile

  # Bound recursive work when a package contains compressed Office files.
  for key, bound in ((resource.RLIMIT_AS, 448 << 20), (resource.RLIMIT_CPU, 18)):
    soft, hard = resource.getrlimit(key)
    if soft == resource.RLIM_INFINITY or soft > bound:
      resource.setrlimit(key, (bound, hard))

  def short(value, limit=160):
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit] + "..."

  def listing(names):
    if not names:
      raise ValueError("no nonempty files besides metadata or placeholders")
    roots = sorted({name.split("/", 1)[0] for name in names})
    return (
        f"{len(names)} nonempty files, roots={short(roots[:8], 140)}, "
        f"members={short(names[:8], 260)}"
    )

  def useful(name):
    return not any(
        part in (".keep", ".gitkeep", ".DS_Store", "__MACOSX", ".git")
        or part.startswith("._") for part in name.split("/")
    )

  def directory(path):
    names = []
    seen = 0
    for base, dirs, files in os.walk(path):
      seen += len(dirs) + len(files)
      if seen > 4000:
        raise ValueError("too many entries to check here, specify individual files")
      dirs[:] = sorted(d for d in dirs if useful(d))
      for name in sorted(files):
        item = Path(base) / name
        if (useful(name) and not item.is_symlink() and item.is_file()
            and item.stat().st_size):
          names.append(item.relative_to(path).as_posix())
    return listing(names)

  office = {
      ".docx": ("word/document.xml", "document"),
      ".xlsx": ("xl/workbook.xml", "workbook"),
      ".pptx": ("ppt/presentation.xml", "presentation"),
  }
  for ext, spec in list(office.items()):
    office[ext[:-1] + "m"] = spec

  def read_xml(z, name):
    raw = z.read(name)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
      raise ValueError(f"unsupported XML declarations in {short(name)}")
    return ET.fromstring(raw)

  def workbook(z, sheets):
    details = []
    rows = errors = pending = 0
    skipped = False
    for sheet in sheets:
      if z.getinfo(sheet).file_size > 6 << 20:
        skipped = True
        continue
      root = read_xml(z, sheet)
      used = 0
      for row in root.iterfind(".//{*}row"):
        populated = False
        for cell in row.findall("{*}c"):
          value = (cell.findtext("{*}v") or "").strip()
          formula = cell.find("{*}f")
          inline = any((t.text or "").strip() for t in cell.iterfind(".//{*}t"))
          populated |= bool(value or formula is not None or inline)
          pending += int(formula is not None and not value)
          errors += int(cell.get("t") == "e" or (
              formula is not None and "#REF!" in (formula.text or "").upper()))
        used += int(populated)
      rows += used
      details.append(used)
      del root
    if not rows and not skipped and not any(n.startswith("xl/media/") for n in z.namelist()):
      raise ValueError("workbook has no populated cells")
    note = f"{len(sheets)} sheets, populated rows per inspected sheet={short(details, 120)}"
    if skipped:
      note += ", oversized sheet omitted"
    if errors or pending:
      note += f", review error cells={errors}, uncached formulas={pending}"
    return note

  def parse_table(raw, ext, contract=None):
    try:
      text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
      return "encoding not UTF-8, check separately"
    delimiter = "\t" if ext == ".tsv" else ","
    rows = bad = 0
    width = None
    fields = (contract or {}).get("fields", [])
    mode = (contract or {}).get("header_rule", "")

    def canonical(name):
      if not mode:
        return name
      key = name.casefold()
      if mode.endswith("+units"):
        key = re.sub(r"\s*\[[^\[\]]{1,40}\]\s*$", "", key)
      if mode.startswith("punctuation"):
        key = re.sub(r"[\W_]+", "", key)
      elif mode.startswith("separator"):
        key = re.sub(r"[ _-]+", "_", key)
      return key

    if len(set(map(canonical, fields))) < len(fields):
      mode = ""
    def allowed(cell, rule):
      if rule["fold"]:
        key = re.sub(r"[\W_]+", "", cell.casefold())
        return any(key == re.sub(r"[\W_]+", "", option.casefold()) for option in rule["options"])
      for option in rule["options"]:
        prefix, tag, _ = option.partition("<")
        if tag and prefix.endswith(":"):
          if cell.startswith(prefix) and cell[len(prefix):].strip():
            return True
        elif cell == option:
          return True
      return False

    positions, choices, violations = [], [], []
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    for row in reader:
      if not any(cell.strip() for cell in row):
        continue
      if not rows and fields:
        headers = list(map(canonical, row))
        missing = [name for name in fields if canonical(name) not in headers]
        repeated = [name for name in fields if headers.count(canonical(name)) > 1]
        if missing or repeated:
          raise ValueError(f"headers from brief missing={short(missing, 380)} repeated={short(repeated)}")
        for field, label, value, other in contract.get("markers", []):
          positions.append((headers.index(canonical(field)), field, label, value, other))
        for field, rule in contract.get("choices", {}).items():
          choices.append((headers.index(canonical(field)), field, rule))
      elif fields and len(violations) < 5:
        if len(row) != width:
          violations.append(f"line {reader.line_num} has {len(row)} fields for {width} headers")
        else:
          for pos, field, label, value, other in positions:
            # A row explicitly labelled as the named type needs its discriminator.
            marked = row[pos] == value
            bare = row[pos].strip("()[]<> ").casefold() == label.casefold()
            companion = not row[pos].strip() and other and other in row
            if not marked and (bare or value in row or label == row[0] or companion):
              violations.append(f"line {reader.line_num} appears to be {label}: verify {field}={value!r}")
            elif marked and other and other not in row:
              violations.append(f"line {reader.line_num} lacks companion marker {other!r}")
          for pos, field, rule in choices:
            if row[pos].strip() and not allowed(row[pos].strip(), rule):
              violations.append(f"line {reader.line_num} check {field} against {short(rule['options'], 160)}")
      width = width or len(row)
      bad += int(len(row) != width)
      rows += 1
    if not rows:
      raise ValueError("no values in table")
    expected = (contract or {}).get("rows")
    if expected is not None and rows - 1 != expected:
      violations.append(f"expected {expected} data rows, found {rows - 1}")
    if violations:
      raise ValueError(short(" | ".join(violations), 610))
    summary = f"{rows} rows, {width} initial columns"
    if rows == 1:
      summary += ", verify this is not just a header"
    if bad:
      summary += f", review {bad} row(s) with different widths"
    return summary

  def inspect_contents(z, names, plan):
    required = plan.get("required", [])
    tables = plan.get("tables", {})
    lookup = set(names)
    for prefix in plan.get("prefixes", []):
      if names and all(name.startswith(prefix) for name in names):
        required = [prefix + n for n in required]
        tables = {prefix + n: spec for n, spec in tables.items()}
        break
    missing = [n for n in required if n not in lookup]
    errors, details = [], []
    if missing:
      errors.append("missing or empty at required path: " + short(missing, 520))
      candidates = [n for n in names if any(n.endswith("/" + key) for key in missing)]
      if candidates:
        errors.append("check ZIP root: " + short(candidates, 240))
    advisory = plan.get("advisory", [])
    if advisory:
      details.append("Confirm against brief: " + short(" ".join(advisory), 450))
    budget = 48 << 20
    for name in sorted(names, key=lambda n: n not in required):
      kind = Path(name).suffix.lower()
      if kind not in {*office, ".csv", ".tsv", ".json", ".pdf", ".ifc", ".dxf"}:
        continue
      item = z.getinfo(name)
      label = short(name, 100)
      if item.file_size > min(12 << 20, budget):
        details.append(label + " omitted by size, verify separately")
        continue
      budget -= item.file_size
      try:
        data = z.read(item)
        if not data.strip():
          raise ValueError("empty content")
        if kind in office:
          info = package(io.BytesIO(data), kind)
          details.append(f"{label}: {short(info, 210)}")
        elif kind in (".csv", ".tsv"):
          contract = tables.get(name)
          if contract is None and missing:
            matches = [tables[n] for n in missing if n in tables and name.endswith("/" + n)]
            if len(matches) == 1:
              contract = matches[0]
          details.append(f"{label}: {parse_table(data, kind, contract)}")
        elif kind == ".json":
          json.loads(data)
        elif kind == ".pdf" and (not data.startswith(b"%PDF-") or b"%%EOF" not in data[-4096:]):
          raise ValueError("bad PDF envelope")
        elif kind == ".ifc" and (b"ISO-10303-21;" not in data[:4096]
                                or b"END-ISO-10303-21;" not in data[-4096:]):
          raise ValueError("bad IFC STEP envelope")
        elif kind == ".dxf" and not data.startswith(b"AutoCAD Binary DXF"):
          if b"SECTION" not in data[:4096].upper() or b"EOF" not in data[-4096:].upper():
            details.append(label + " lacks expected DXF markers, verify separately")
      except Exception as exc:
        errors.append(f"{label}: {type(exc).__name__}: {short(exc, 520)}")
      if len(errors) >= 10:
        break
    if errors:
      raise ValueError(short(" | ".join(errors), 1600))
    return short(" | ".join(details), 1800) if details else ""

  def package(path, ext, plan=None):
    with zipfile.ZipFile(path) as archive:
      members = archive.infolist()
      names, seen = [], set()
      for item in members:
        name = item.filename
        if (name.startswith("/") or "\\" in name or ".." in name.split("/")
            or re.match(r"^[A-Za-z]:", name) or stat.S_ISLNK(item.external_attr >> 16)):
          raise ValueError(f"unsafe member {short(name)}")
        if name in seen:
          raise ValueError(f"duplicate member {short(name)}")
        seen.add(name)
        if not item.is_dir() and item.file_size and useful(name):
          names.append(name)
      summary = listing(names)
      total = sum(item.file_size for item in members)
      if len(members) <= 3000 and total <= 64 * 1024**2:
        bad = archive.testzip()
        if bad is not None:
          raise ValueError(f"CRC failure in {short(bad)}")
      else:
        summary += " (large archive, CRC not tested)"
      if ext in office:
        main, tag = office[ext]
        for part, expected in (("[Content_Types].xml", "Types"), (main, tag)):
          if part not in names:
            raise ValueError(f"missing Office part {part}")
          if archive.getinfo(part).file_size > 8 * 1024**2:
            summary += f" ({part} too large to parse)"
            continue
          root = read_xml(archive, part)
          if root.tag.rsplit("}", 1)[-1] != expected:
            raise ValueError(f"invalid root element in {part}")
        if tag == "workbook":
          sheets = [n for n in names if re.fullmatch(r"xl/worksheets/[^/]+\.xml", n)]
          if not sheets:
            raise ValueError("workbook contains no worksheets")
          if total <= 64 << 20:
            summary = workbook(archive, sheets) + ", " + summary
          else:
            summary = f"{len(sheets)} sheets, cell review skipped, " + summary
        if tag == "presentation":
          slides = [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
          if not slides:
            raise ValueError("presentation contains no slides")
          summary = f"{len(slides)} slide(s), " + summary
        if tag == "document" and archive.getinfo(main).file_size <= 8 * 1024**2:
          text = short(" ".join(root.itertext()))
          if not text and not any(n.startswith("word/media/") for n in names):
            raise ValueError("document has no text or embedded media")
          summary = f"document text={text!r}, " + summary
      if ext == ".zip":
        info = inspect_contents(archive, names, plan or {})
        if info:
          summary += " | " + info
      return summary

  def check(path):
    if path.is_symlink():
      raise ValueError("symlink, deliver a regular file")
    if path.is_dir():
      return directory(path)
    if not path.is_file():
      raise ValueError("missing or not a regular file")
    size = path.stat().st_size
    if not size:
      raise ValueError("empty file")
    key = str(path)
    if (originals and key in originals and size <= 8 << 20
        and hashlib.sha256(path.read_bytes()).hexdigest() == originals[key]):
      raise ValueError("unchanged starter file. Complete the requested work and save it here")
    ext = path.suffix.lower()
    prefix = f"{size} bytes, "
    if ext in office or ext in (".zip", ".ifczip", ".odt", ".ods", ".odp"):
      return prefix + package(path, ext, (plans or {}).get(key))
    with path.open("rb") as f:
      head = f.read(4096)
      f.seek(max(0, size - 4096))
      tail = f.read()
    magic = {
        ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",),
        ".gif": (b"GIF87a", b"GIF89a"), ".tif": (b"II*\x00", b"MM\x00*"),
        ".gz": (b"\x1f\x8b",), ".xz": (b"\xfd7zXZ\x00",), ".bz2": (b"BZh",),
        ".doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    }
    kind = {".jpeg": ".jpg", ".tiff": ".tif", ".tgz": ".gz",
            ".xls": ".doc", ".ppt": ".doc"}.get(ext, ext)
    if kind in magic:
      if not head.startswith(magic[kind]):
        raise ValueError(f"bad {ext} signature")
      return prefix + f"{ext} signature present"
    if ext == ".pdf":
      if not head.startswith(b"%PDF-") or b"%%EOF" not in tail:
        raise ValueError("bad PDF header or missing EOF marker")
      return prefix + "PDF header and EOF present"
    if ext == ".ifc":
      if b"ISO-10303-21;" not in head or b"END-ISO-10303-21;" not in tail:
        raise ValueError("missing IFC STEP envelope")
      return prefix + "IFC STEP envelope present"
    if ext in (".py", ".json"):
      if size > 8 * 1024**2:
        raise ValueError("too large for syntax check, verify separately")
      raw = path.read_bytes()
      if ext == ".py":
        compile(raw, str(path), "exec", dont_inherit=True)
        prefix += "syntax OK, "
      else:
        data = json.loads(raw)
        prefix += f"JSON {type(data).__name__}, "
    if b"\x00" in head:
      if ext in (".csv", ".tsv", ".md", ".txt", ".py"):
        raise ValueError("binary content in a text file, check encoding")
      return prefix + "binary, format not checked"
    if size <= len(head) and not head.strip():
      raise ValueError("only whitespace")
    return prefix + "preview=" + repr(short(head.decode("utf-8-sig", "replace")))

  rows = []
  failed = not paths
  for name in paths:
    try:
      if not name:
        raise ValueError("empty path")
      detail = check(Path(name))
      rows.append(f"OK {short(name)!r} {detail}")
    except Exception as exc:
      rows.append(f"FAIL {short(name)!r} {type(exc).__name__}: {short(exc, 1800)}")
      failed = True
  print("CHECK FAILED" if failed else "CHECK OK")
  for row in rows:
    print(row)
  return int(failed)


def build_command(paths: list[str], originals: dict[str, str] | None = None,
                  plans: dict | None = None) -> str:
  """Send the checker and literal path strings, never task code, to Python."""
  args = ([str(path) for path in paths], originals, plans)
  program = inspect.getsource(inspect_deliverables)
  program += f"\nraise SystemExit(inspect_deliverables(*{args!a}))"
  return "python3 -IBS -W ignore::SyntaxWarning -c " + shlex.quote(program)
