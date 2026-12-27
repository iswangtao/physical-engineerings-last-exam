"""Read-only structural checks executed inside the task container."""

import inspect
import posixpath
import shlex


def binary_hint(path: str, members=()) -> str:
  """Explain how to create a binary file without writing text over it."""
  normalized = posixpath.normpath(path)
  parts = normalized.split("/")
  directory = path.endswith(("/", "/."))
  ext = posixpath.splitext(normalized)[1].lower()
  for parent in (parts if directory else parts[:-1]):
    if (posixpath.splitext(parent)[1].lower() in (".xlsx", ".xlsm")
        and (directory or not ext or any(posixpath.basename(n).casefold() == parent.casefold()
                                         for n in members))):
      return (f"{parent[:120]} must be a workbook file. Each sheet belongs inside the same file. "
              "Use write_workbook for a supplied template, or create all sheets with openpyxl, "
              "save once and reopen the workbook to check names and values.")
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


def parse_table(raw, ext, contract=None, reviews=None):
  """Apply the same brief to an in-memory draft or a reopened archive member."""
  import csv
  import io
  import re

  def short(value, limit=160):
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit] + "..."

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

  positions, choices, violations, numeric = [], [], [], []
  key_index, marker_index = None, None
  prices, misplaced, gaps = [], [], {}
  group = (contract or {}).get("grouping") or {}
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
      for field in fields:
        if field.casefold() in ("quantity", "qty", "count", "unit_price", "extended_price"):
          numeric.append((headers.index(canonical(field)), field))
      if reviews is not None and len(headers) == len(fields) and len(headers) <= 80:
        if (group.get("marker") and group.get("companion") and len(group.get("keys", [])) == 1
            and group["keys"][0] in fields and group.get("column") in fields):
          key_index = headers.index(canonical(group["keys"][0]))
          marker_index = headers.index(canonical(group["column"]))
        if {"quantity", "unit_price", "extended_price"}.issubset(fields):
          prices = [(headers.index(canonical(f)), f) for f in ("quantity", "unit_price", "extended_price")]
    elif fields and len(violations) < 5:
      if len(row) != width:
        violations.append(f"line {reader.line_num} has {len(row)} fields for {width} headers")
      else:
        for pos, field in numeric:
          cell = " ".join(row[pos].casefold().split())
          if (len(cell) <= 256 and re.fullmatch(r"\[ ?(?:sum of|insert|enter|compute|calculate|fill in) [^\[\]]+\]", cell)
              and field not in contract.get("choices", {})):
            violations.append(f"line {reader.line_num} has an unfilled {field} instruction. "
                              "Use the records or the brief's explicit missing-value convention.")
            break
        if key_index is not None and row[marker_index].strip() != group["marker"]:
          prefix, sep, tail = row[key_index].rpartition(",")
          if sep and prefix.strip() and tail.strip() == group["marker"] and len(misplaced) < 6:
            misplaced.append(reader.line_num)
        for position, field in prices:
          if row[position].strip().casefold() in ("", "n/a", "na", "tbd", "null", "?"):
            lines = gaps.setdefault(field, [])
            if len(lines) < 6:
              lines.append(reader.line_num)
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
  if fields and bad:
    violations.insert(0, f"{bad} of {rows - 1} data rows have the wrong width. "
                      "Quote cells containing delimiters or use csv.writer.")
  if violations:
    raise ValueError(short(" | ".join(violations), 610))
  if misplaced:
    reviews.append(f"Check lines {misplaced}. {group['marker']!r} is inside {group['keys'][0]}. "
                   f"Verify {group['column']} and companion {group['companion']!r} against the brief.")
  if gaps:
    details = ", ".join(f"{k} lines {v}" for k,v in gaps.items())
    reviews.append("Cannot verify price extensions. Check applicability and column alignment for " + details + ".")
  summary = f"{rows} rows, {width} initial columns"
  if rows == 1:
    summary += ", verify this is not just a header"
  if bad:
    summary += f", review {bad} row(s) with different widths"
  return summary

def inspect_deliverables(paths, originals=None, plans=None):
  """Check named paths without executing code or extracting archive members."""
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

  office = {
      ".docx": ("word/document.xml", "document"),
      ".xlsx": ("xl/workbook.xml", "workbook"),
      ".pptx": ("ppt/presentation.xml", "presentation"),
  }
  for ext, spec in list(office.items()):
    office[ext[:-1] + "m"] = spec
  legacy = {".doc", ".xls", ".ppt"}
  flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW

  def drawing(data):
    """Check the outer records only. Never infer that entities or layers are correct."""
    if data.startswith(b"AutoCAD Binary DXF\r\n\x1a\x00"):
      if len(data) <= 22:
        raise ValueError("empty binary DXF")
      return "binary DXF signature only, reopen with a CAD reader"
    with io.BytesIO(data.removeprefix(b"\xef\xbb\xbf")) as stream:
      section = end = eof = False
      for count, code in enumerate(stream):
        if count >= 400000:
          raise ValueError("DXF inspection incomplete beyond 400000 pairs")
        value = stream.readline()
        if code.strip() != b"0":
          continue
        record = value.strip().upper()
        if record == b"SECTION":
          section = True
        elif record == b"ENDSEC" and section:
          end = True
        elif record == b"EOF" and end:
          eof = True
          break
    if not eof:
      raise ValueError("expected DXF group 0 SECTION, ENDSEC and EOF in order. "
                       "Generate the drawing with ezdxf and reopen it with ezdxf.readfile.")
    return "DXF section markers present, geometry unchecked"

  def directory(path, root_fd, word):
    names = []
    seen = checked = documents = skipped = locks = 0
    budget = {"bytes": 64 << 20, "expanded": 128 << 20}

    def walk(fd, prefix, depth):
      nonlocal seen, checked, documents, skipped, locks
      if depth > 12:
        raise ValueError("directory inspection incomplete beyond 12 levels")
      with os.scandir(fd) as entries:
        for item in entries:
          seen += 1
          if seen > 4000:
            raise ValueError("directory inspection incomplete beyond 4000 entries")
          if not useful(item.name):
            continue
          rel = prefix / item.name
          info = item.stat(follow_symlinks=False)
          if stat.S_ISDIR(info.st_mode):
            if rel.suffix.lower() in (".xlsx", ".xlsm"):
              raise ValueError(f"{short(rel)} is a directory. Save all sheets in a workbook file.")
            child = os.open(item.name, flags | os.O_DIRECTORY, dir_fd=fd)
            try:
              walk(child, rel, depth + 1)
            finally:
              os.close(child)
            continue
          if item.name.startswith("~$"):
            locks += 1
            continue
          if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            skipped += 1
            continue
          ext = rel.suffix.lower()
          if ext in office or ext in legacy:
            try:
              if checked >= 32:
                raise ValueError("inspection incomplete beyond 32 Office files")
              with os.fdopen(os.open(item.name, flags, dir_fd=fd), "rb") as source:
                check_file(path / rel, source, budget)
            except Exception as exc:
              raise ValueError(f"{short(rel)}: {type(exc).__name__}: {short(exc, 400)}") from exc
            checked += 1
            documents += int(ext in (".docx", ".docm", ".doc"))
          elif not info.st_size:
            skipped += 1
            continue
          names.append(str(rel))

    walk(root_fd, Path(), 0)
    if word and not documents:
      raise ValueError("missing required Word document (.docx, .docm or .doc)")
    return (listing(sorted(names)) + f"; checked {checked} Office files "
            f"(OOXML structure, legacy signatures only), Word={documents}; "
            f"other files listed only={len(names)-checked}; {locks} locks and {skipped} "
            "links, empty or special files skipped")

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

  warnings = []
  row_notes = []
  revisions = []
  archived = {}
  compared = set()
  comparison_budget = 32 << 20

  def check_groups(text, kind, rule):
    """Locate repeated keys and missing companion rows without copying cell data into the report."""
    import csv
    reader = csv.reader(io.StringIO(text, newline=""), delimiter="\t" if kind == ".tsv" else ",", strict=True)
    header = next(reader, [])
    columns = rule["keys"]
    marker = rule.get("marker")
    if len(set(header)) != len(header) or not set(columns) <= set(header):
      return
    positions = [header.index(col) for col in columns]
    if marker:
      if rule["column"] not in header:
        return
      index = header.index(rule["column"])
    required, seen = {}, {}
    repeated, examples = 0, []
    for row in reader:
      if not any(s.strip() for s in row):
        continue
      line = reader.line_num
      if line > 10001 or len(row) != len(header):
        return
      key = tuple(row[p] for p in positions)
      if any(not s or s != s.strip() or len(s) > 150 for s in key):
        return
      if marker and row[index] != marker:
        required.setdefault(key, line)
        continue
      if key in seen:
        repeated += 1
        if len(examples) < 3:
          examples.append((seen[key], line))
      else:
        seen[key] = line
    missing = [line for k, line in required.items() if k not in seen]
    if repeated or missing:
      which = f"{marker} with {rule['companion']}" if marker else "row"
      note = f"Verify one {which} per {short(columns, 150)}."
      if missing:
        note += f" Missing for {len(missing)} distinct keys, see source lines {missing[:4]}."
      if repeated:
        note += f" Repeated {repeated} times, see line pairs {examples}."
      return note

  def check_amounts(inputs):
    """Flag arithmetic for review only. The contract still governs scope and rounding."""
    import csv
    from decimal import Decimal, localcontext
    reports = []
    groups = {"quantity": [], "count": []}

    def number(value):
      s = value.strip()
      if len(s) <= 32 and re.fullmatch(r"-?\$?([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", s):
        return Decimal(s.replace(",", "").replace("$", ""))
      return None

    def name(s):
      return re.sub(r"[ -]+", "_", s.strip().casefold())

    def examine(filename, text, ext, fields):
      reader = csv.reader(io.StringIO(text, newline=""), delimiter="\t" if ext == ".tsv" else ",", strict=True)
      header = [name(x) for x in next(reader, [])]
      if (not header or len(set(header)) != len(header) or len(header) > 80 or
          set(header) != {name(x) for x in fields}):
        return
      columns = set(header)
      cost = {"unit_price", "extended_price", "quantity"} <= columns
      measures = columns & {"count", "quantity"}
      if not cost and (len(measures) != 1 or columns & {"unit_price","unit","units","currency"}):
        return
      keys = [k for k in header if re.fullmatch(r"(?:\w+_)?(?:mark|id|tag|code)", k)]
      if not cost and not keys:
        return
      wrong = 0
      examples, rows = [], []
      for row in reader:
        n = reader.line_num
        if not any(x.strip() for x in row):
          continue
        if n > 10001 or len(row) != len(header):
          return
        record = dict(zip(header, row))
        if cost:
          qty, price, total = (number(record[k]) for k in ("quantity", "unit_price", "extended_price"))
          if None in (qty, price, total):
            continue
          if abs(qty * price - total) > Decimal("0.005"):
            wrong += 1
            if len(examples) < 3:
              examples.append(f"line {n} {qty} x {price} = {qty * price}, reported {total}")
        else:
          field = next(iter(measures))
          value = record[field].strip()
          if not re.fullmatch("[0-9]{1,15}", value):
            return
          rows.append((n, int(value), tuple(record[k] for k in keys)))
      if wrong:
        reports.append(f"{short(filename, 90)!r} {wrong} price extensions to verify. " + ". ".join(examples))
      if rows:
        groups[field].append((filename, keys, rows))

    def subtotal(table, key, unique):
      totals = {}
      index = table[1].index(key)
      for line, value, codes in table[2]:
        code = codes[index]
        if not code.strip() or code != code.strip() or (unique and code in totals):
          return None
        prior, start = totals.get(code, (0, line))
        totals[code] = (prior + value, start)
      return totals

    with localcontext() as ctx:
      ctx.prec = 96
      for item in inputs:
        examine(*item)
      if len(groups["quantity"]) == len(groups["count"]) == 1:
        left, right = groups["quantity"][0], groups["count"][0]
        common = set(left[1]) & set(right[1])
        if len(common) == 1:
          key = next(iter(common))
          a, b = subtotal(left, key, True), subtotal(right, key, False)
          if a and b and a.keys() & b.keys():
            diff = [k for k in a if k in b and a[k][0] != b[k][0]]
            only_left = sum(k not in b and a[k][0] > 0 for k in a)
            only_right = len(b.keys() - a.keys())
            if diff or only_left or only_right:
              examples = [f"line {a[k][1]} quantity {a[k][0]} vs {b[k][0]} from line {b[k][1]}"
                          for k in diff[:3]]
              reports.append(f"{short(left[0], 80)!r} quantity vs {short(right[0], 80)!r} "
                             f"sum of counts by {short(key, 48)!r}. Unequal {len(diff)}, "
                             f"positive summary only {only_left}, detail only {only_right}. "
                             + ". ".join(examples))
    return reports

  def inspect_contents(z, names, plan):
    required = plan.get("required", [])
    options = plan.get("alternatives", [])
    tables = plan.get("tables", {})
    recent = plan.get("revisions", {})
    compare = {n:n for n in plan.get("compare_sources", [])}
    compared.update(compare)
    lookup = set(names)
    for prefix in plan.get("prefixes", []):
      if names and all(name.startswith(prefix) for name in names):
        required = [prefix + n for n in required]
        options = [prefix + n for n in options]
        tables = {prefix + n: spec for n, spec in tables.items()}
        recent = {prefix + n: digest for n, digest in recent.items()}
        compare = {prefix + n: original for n, original in compare.items()}
        break
    missing = [n for n in required if n not in lookup]
    errors, details, inputs = [], [], []
    folders = sorted({part for item in z.infolist() for part in item.filename.split("/")[:-1]
                      if Path(part).suffix.lower() in (".xlsx", ".xlsm")})
    if folders:
      errors.append("workbooks stored as directories: " + short(folders, 200)
                    + ". Save each as a single workbook file and rebuild the ZIP.")
    if options:
      present = [name for name in options if name in lookup]
      if not present:
        errors.append("missing report at required path, choose one of " + short(options, 420))
      elif len(present) > 1:
        details.append("Multiple report formats found. Check the intended revision.")
      for name in present:
        if name.lower().endswith(".md") and not z.read(name)[:65536].strip():
          errors.append("report has no visible text at the start: " + short(name, 100))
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
          issues = []
          details.append(f"{label}: {parse_table(data, kind, contract, issues)}")
          if issues:
            row_notes.append(f"{short(label, 90)!r} " + " ".join(issues))
          if (name in tables and item.file_size <= 512 << 10 and len(inputs) < 16
              and contract.get("fields") and len(contract["fields"]) <= 80):
            try:
              text = data.decode("utf-8-sig")
              inputs.append((name, text, kind, contract["fields"]))
              if contract.get("grouping"):
                note = check_groups(text, kind, contract["grouping"])
                if note:
                  row_notes.append(f"{short(label, 90)!r} {note}")
            except UnicodeError:
              pass
        elif kind == ".json":
          json.loads(data)
        elif kind == ".pdf" and (not data.startswith(b"%PDF-") or b"%%EOF" not in data[-4096:]):
          raise ValueError("bad PDF envelope")
        elif kind == ".ifc" and (b"ISO-10303-21;" not in data[:4096]
                                or b"END-ISO-10303-21;" not in data[-4096:]):
          raise ValueError("bad IFC STEP envelope")
        elif kind == ".dxf":
          drawing(data)
      except Exception as exc:
        errors.append(f"{label}: {type(exc).__name__}: {short(exc, 520)}")
      if len(errors) >= 10:
        break
    if errors:
      raise ValueError(short(" | ".join(errors), 1600))
    # Keep live file comparisons separate from the history of tool writes.
    if recent or compare:
      remaining = 32 << 20
      for name in required + options:
        if (name not in recent and name not in compare) or name not in lookup:
          continue
        member = z.getinfo(name)
        if member.file_size > remaining:
          revisions.append(f"Compare {short(name, 100)!r} manually. Revision check size limit reached.")
          continue
        remaining -= member.file_size
        digest = hashlib.sha256()
        with z.open(member) as stream:
          for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
        if name in compare:
          archived[compare[name]] = digest.hexdigest()
        if name in recent and digest.hexdigest() != recent[name]:
          revisions.append(f"ZIP member {short(name, 100)!r} differs from the last recorded full write. "
                           "Check the intended revision before repacking.")
    if inputs and len(inputs) == len(tables):
      try:
        warnings.extend(check_amounts(inputs))
      except (ArithmeticError, ValueError, MemoryError):
        warnings.append("Reconcile numeric fields separately.")
    return short(" | ".join(details), 1800) if details else ""

  def package(path, ext, plan=None, budget=None):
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
      if budget is not None:
        if len(members) > 3000 or total > min(64 << 20, budget["expanded"]):
          raise ValueError("Office inspection incomplete: member or expanded size limit")
        budget["expanded"] -= total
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
            if budget is not None:
              raise ValueError(f"Office inspection incomplete: {part} exceeds 8 MiB")
            summary += f" ({part} too large to parse)"
            continue
          root = read_xml(archive, part)
          if root.tag.rsplit("}", 1)[-1] != expected:
            raise ValueError(f"invalid root element in {part}")
        if tag == "workbook":
          sheets = [n for n in names if re.fullmatch(r"xl/worksheets/[^/]+\.xml", n)]
          if not sheets:
            raise ValueError("workbook contains no worksheets")
          if budget is not None and any(archive.getinfo(n).file_size > 6 << 20 for n in sheets):
            raise ValueError("Office inspection incomplete: worksheet exceeds 6 MiB")
          if total <= 64 << 20:
            summary = workbook(archive, sheets) + ", " + summary
          else:
            summary = f"{len(sheets)} sheets, cell review skipped, " + summary
        if tag == "presentation":
          slides = [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
          if not slides:
            raise ValueError("presentation contains no slides")
          if budget is not None:
            for slide in slides:
              if archive.getinfo(slide).file_size > 6 << 20:
                raise ValueError("Office inspection incomplete: slide exceeds 6 MiB")
              if read_xml(archive, slide).tag.rsplit("}", 1)[-1] != "sld":
                raise ValueError(f"invalid slide {short(slide)}")
          summary = f"{len(slides)} slide(s), " + summary
        if tag == "document" and archive.getinfo(main).file_size <= 8 * 1024**2:
          text = short(" ".join(root.itertext()))
          media = any(n.startswith("word/media/") for n in names)
          if budget is not None:
            media = media and any(e.tag.rsplit("}", 1)[-1] in ("drawing", "pict", "object")
                                  for e in root.iter())
            if not media and text.strip(" []<>.:-").casefold() in (
                "placeholder", "todo", "tbd", "insert text here"):
              raise ValueError("Word document contains only placeholder text")
          if not text and not media:
            raise ValueError("document has no text or embedded media")
          summary = f"document text={text!r}, " + summary
      if ext == ".zip":
        info = inspect_contents(archive, names, plan or {})
        if info:
          summary += " | " + info
      return summary

  def plan_for(path):
    return (plans or {}).get(os.path.abspath(path), (plans or {}).get(str(path), {}))

  def check(path):
    # Open each component separately. No intermediate or final symlink is followed.
    fd = os.open(path.anchor or ".", flags | os.O_DIRECTORY)
    try:
      parts = path.parts[1:] if path.anchor else path.parts
      for index, part in enumerate(parts):
        if part == "..":
          raise ValueError("specify the destination without parent traversal")
        mode = os.O_DIRECTORY if index + 1 < len(parts) else 0
        child = os.open(part, flags | mode, dir_fd=fd)
        os.close(fd)
        fd = child
      word = plan_for(path).get("required_format") == "word"
      if stat.S_ISDIR(os.fstat(fd).st_mode):
        if plan_for(path).get("source_member"):
          raise ValueError("expected a source file, found a directory")
        if plan_for(path).get("required_format") == "python":
          raise ValueError("expected a Python file, found a directory")
        if not word and path.suffix.lower() == ".zip":
          raise ValueError("expected one ZIP file, found a directory. Keep source files separate.")
        if not word and path.suffix.lower() in (".xlsx", ".xlsm"):
          raise ValueError("expected a workbook file, found a directory. "
                           "Save all sheets together with openpyxl or use write_workbook on a template.")
        return directory(path, fd, word)
      if word:
        raise ValueError("expected an output directory containing a Word document")
      with os.fdopen(fd, "rb", closefd=False) as source:
        return check_file(path, source)
    finally:
      os.close(fd)

  def check_file(path, source, budget=None):
    nonlocal comparison_budget
    info = os.fstat(source.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
      raise ValueError("missing or not a regular file")
    size = info.st_size
    if not size:
      raise ValueError("empty file")
    if budget is not None:
      if size > min(32 << 20, budget["bytes"]):
        raise ValueError("Office inspection incomplete: 32 MiB file or 64 MiB directory limit")
      budget["bytes"] -= size
    key = str(path)
    if originals and size <= 8 << 20:
      digest = originals.get(os.path.abspath(path), originals.get(key))
      if digest:
        if hashlib.sha256(source.read(size)).hexdigest() == digest:
          raise ValueError("unchanged starter file. Complete the requested work and save it here")
        source.seek(0)
    ext = path.suffix.lower()
    prefix = f"{size} bytes, "
    member = plan_for(path).get("source_member")
    if member and member in compared and member not in archived:
      raise ValueError("could not compare this source. Check the archive, selected format and size limits")
    if member and member in archived:
      if size > comparison_budget:
        raise ValueError("source comparison over 32 MiB, check separately")
      comparison_budget -= size
      if hashlib.sha256(source.read(size)).hexdigest() != archived[member]:
        raise ValueError("source differs from the ZIP member. Verify the intended revision before repacking")
      source.seek(0)
      prefix += "matches ZIP member, "
    if ext in (".csv", ".tsv") and (table := plan_for(path).get("source_table")):
      if size > 12 << 20:
        raise ValueError("source table over 12 MiB, check separately")
      reviews = []
      summary = parse_table(source.read(size), ext, table, reviews)
      row_notes.extend(f"{short(path.name, 90)!r} {note}" for note in reviews[:2])
      return prefix + "source table, " + summary
    if ext in office or ext in (".zip", ".ifczip", ".odt", ".ods", ".odp"):
      return prefix + package(source, ext, plan_for(path), budget)
    if ext == ".dxf":
      if size > 12 << 20:
        return prefix + "DXF over 12 MiB, verify separately"
      return prefix + drawing(source.read(size))
    head = source.read(4096)
    source.seek(max(0, size - 4096))
    tail = source.read(4096)
    magic = {
        ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",),
        ".gif": (b"GIF87a", b"GIF89a"), ".tif": (b"II*\x00", b"MM\x00*"),
        ".gz": (b"\x1f\x8b",), ".xz": (b"\xfd7zXZ\x00",), ".bz2": (b"BZh",),
        ".doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    }
    kind = ".doc" if ext in legacy else {".jpeg": ".jpg", ".tiff": ".tif", ".tgz": ".gz"}.get(ext, ext)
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
      source.seek(0)
      raw = source.read(size)
      if ext == ".py":
        script = plan_for(path).get("required_format") == "python"
        try:
          compile(raw, str(path), "exec", dont_inherit=True)
        except SyntaxError as exc:
          if not script:
            raise
          raise type(exc)(f"line {exc.lineno}, column {exc.offset}: " + short(exc.msg, 160)) from None
        if script:
          if not raw.strip():
            raise ValueError("empty script")
          return prefix + "syntax OK. Script not executed by this check."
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
  for note in revisions[:5]:
    print("REVIEW PACKAGE", short(note, 360))
  for note in warnings[:5]:
    print("REVIEW AMOUNTS", short(note, 580))
  for note in row_notes[:5]:
    print("REVIEW ROWS", short(note, 430))
  for row in rows:
    print(row)
  return int(failed)


def build_command(paths: list[str], originals: dict[str, str] | None = None,
                  plans: dict | None = None) -> str:
  """Send the checker and literal path strings, never task code, to Python."""
  args = ([str(path) for path in paths], originals, plans)
  program = inspect.getsource(parse_table) + "\n" + inspect.getsource(inspect_deliverables)
  program += f"\nraise SystemExit(inspect_deliverables(*{args!a}))"
  return "python3 -IBS -W ignore::SyntaxWarning -c " + shlex.quote(program)
