"""Write supplied results into simple worksheet templates on the task machine."""
import inspect
import json
import re
import shlex


def command(members, update=None):
  names = [p for p in members if re.fullmatch(r"(?i)[a-z0-9_][a-z0-9_ +().-]{0,105}\.xlsx", p)]
  payload = json.dumps([names, update], allow_nan=False, separators=(",", ":"))
  script = inspect.getsource(process) + """
import json, sys
try:
  result = process(*json.loads(sys.argv[1]))
except Exception as e:
  print("Workbook operation failed:", str(e)[:500])
  sys.exit(1)
print(json.dumps(result, allow_nan=False))
"""
  cmd = ("OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python3 -IB -c "
         + shlex.quote(script) + " " + shlex.quote(payload))
  if len(cmd) > 93000:
    raise ValueError("send fewer worksheets per call or use a script for large schedules")
  return cmd


def process(members, update):
  import hashlib, io, math, os, re, secrets, stat, zipfile
  from contextlib import ExitStack
  from openpyxl import load_workbook
  from xml.etree import ElementTree as ET

  def require(test, message):
    if not test:
      raise ValueError(message)

  def digest(raw):
    return hashlib.sha256(raw).hexdigest()

  def read(folder, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as f:
      info = os.fstat(fd)
      require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= 4 << 20,
              "expected a single regular file up to 4 MiB")
      data = f.read((4 << 20) + 1)
      require(len(data) == info.st_size, "size changed")
      return data

  def values(ws):
    rows = list(ws.values)
    while rows and all(x is None for x in rows[-1]):
      rows.pop()
    return rows

  def template(name):
    stem = name[:-5].casefold()
    options = {s + ".xlsx" for s in (stem, stem+"_template", "template_"+stem)}
    found = [item for item in names if item.casefold() in options]
    require(len(found) == 1, "need a unique matching template")
    data = read(folder, found[0])
    with zipfile.ZipFile(io.BytesIO(data)) as z:
      require(len(z.infolist()) == len(set(z.namelist())) <= 80 and
              sum(p.file_size for p in z.infolist()) <= 4 << 20, "complex workbook")
      for p in z.infolist():
        require(re.fullmatch(r"\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:app|core)\.xml|"
                             r"xl/(?:_rels/workbook\.xml\.rels|(?:theme/theme1|worksheets/sheet\d+|"
                             r"workbook|styles|sharedStrings)\.xml)", p.filename), "unsupported part")
        xml = z.read(p)
        require(not any(t in xml for t in (b"\0", b"<!DOCTYPE", b"<!ENTITY")), "unsupported XML")
        if p.filename.endswith(".rels"):
          for link in ET.fromstring(xml):
            require(link.get("TargetMode", "Internal") == "Internal" and
                    not re.search(r":|\.\.|^//", link.get("Target","")), "external link")
    wb = load_workbook(io.BytesIO(data), keep_links=False)
    require(0 < len(wb.sheetnames) <= 24 and not wb.defined_names, "complex workbook")
    schema = {}
    for ws in wb:
      require(ws.sheet_state == "visible" and not ws.protection.sheet and not ws.merged_cells.ranges
              and ws.max_row <= 501 and 1 <= ws.max_column <= 64 and not ws.tables
              and not ws.auto_filter.ref and not ws.data_validations.dataValidation,
              "use a script for this layout")
      require(all(c.data_type not in ("e", "f") for row in ws for c in row), "formula or error")
      headers, *rows = values(ws)
      require(all(isinstance(h, str) and h.strip() and len(h) <= 128 for h in headers)
              and len({h.casefold().strip() for h in headers}) == len(headers), "ambiguous headers")
      keys = []
      if rows:
        width = next((i for i,v in enumerate(rows[0]) if v is None), len(headers))
        require(0 < width < len(headers), "populated worksheet")
        for row in rows:
          key = row[:width]
          require(all(isinstance(x,str) and x.strip() for x in key)
                  and all(x is None for x in row[width:]) and key not in keys,
                  "only unique leading labels are supported")
          keys.append(key)
      schema[ws.title] = {"columns": headers, "keys": keys}
    return data, wb, {"template": found[0], "sha": digest(data), "sheets": schema}

  def validate(row, columns):
    require(isinstance(row, list) and len(row) == len(columns), "expected columns " + repr(columns))
    for x in row:
      if isinstance(x, str):
        require(0 < len(x) <= 4096 and x.strip() and not x.lstrip().startswith("=")
                and not re.search(r"[\x00-\x08\x0b-\x1f]", x)
                and not re.fullmatch(r"(?i)TBD|TODO|placeholder|<[^<>]+>", x.strip()),
                "use literal data, null for blanks, no placeholders or formulas")
      else:
        require(x is None or isinstance(x,(int,float)) and math.isfinite(x)
                and (not isinstance(x,int) or abs(x) < 10**15), "invalid cell")
    require(any(x is not None for x in row) and tuple(row) != columns, "supply data without headers")

  with ExitStack() as stack:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    root = os.open(".", flags)
    stack.callback(os.close, root)
    folder = os.open("templates", flags, dir_fd=root)
    stack.callback(os.close, folder)
    names = os.listdir(folder)
    if update is None:
      found = {}
      for name in members[:12]:
        try:
          _, _, info = template(name)
          found[name] = info
        except Exception:
          continue
      return found

    name, pin, previous, sheets = update
    require(name in members and isinstance(sheets, list) and 1 <= len(sheets) <= 24,
            "choose a listed workbook and supply at least one sheet")
    data, original, info = template(name)
    require(info["sha"] == pin, "template changed, check the source")
    if previous:
      data = read(root, name)
      require(digest(data) == previous, "draft changed externally, inspect it before editing")
    else:
      require(not os.path.lexists(name), "destination already exists, use a script to edit it")
    wb = load_workbook(io.BytesIO(data), keep_links=False)
    touched = set()
    for item in sheets:
      title, rows = item["name"], item["rows"]
      require(title in info["sheets"] and title not in touched, "unknown or repeated sheet " + repr(title))
      touched.add(title)
      fields = info["sheets"][title]
      keys, columns = fields["keys"], fields["columns"]
      require(isinstance(rows, list) and 1 <= len(rows) <= 4000, "provide 1 to 4000 rows")
      for row in rows:
        validate(row, columns)
      ws = wb[title]
      if keys:
        width = len(keys[0])
        supplied = {tuple(row[:width]):row for row in rows}
        require(len(supplied) == len(rows) == len(keys) and set(supplied) == set(keys),
                "preserve every template key exactly once in " + title)
        rows = [supplied[key] for key in keys]
        require(all(any(v is not None for v in r[width:]) for r in rows), "each key needs a result")
      if ws.max_row > len(rows)+1:
        ws.delete_rows(len(rows)+2, ws.max_row-len(rows)-1)
      for i,row in enumerate(rows, 2):
        for j,x in enumerate(row, 1):
          cell = ws.cell(i, j)
          cell.value = x
          require(cell.data_type not in ("e", "f"), "invalid value or formula")
      require(values(ws)[1:] == [tuple(row) for row in rows], "cell conversion failed")
    buffer = io.BytesIO()
    wb.save(buffer)
    raw = buffer.getvalue()
    require(len(raw) <= 4 << 20, "use a script for large workbooks")
    saved = load_workbook(io.BytesIO(raw), keep_links=False)
    require(saved.sheetnames == original.sheetnames, "worksheet mismatch")
    counts, blanks = {}, {}
    for ws in saved:
      title = ws.title
      actual, wanted, initial = values(ws), values(wb[title]), values(original[title])
      require(actual[0] == initial[0] and len(actual) == len(wanted), "header or row count changed")
      for a,b in zip(actual, wanted):
        require(len(a) == len(b) and all((type(x) is type(y) and x == y)
                or (type(x) in (int,float) and type(y) in (int,float)
                    and math.isclose(x, y, rel_tol=1e-15)) for x,y in zip(a,b)),
                "saved values changed in " + title)
      counts[title] = len(actual)-1 if actual != initial else 0
      if counts[title] and any(None in row for row in actual[1:]):
        blanks[title] = sum(row.count(None) for row in actual[1:])
    require(all(counts[t] for t in touched), "no new data")
    tmp = ".schedule-" + secrets.token_hex(16)
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=root)
    try:
      with os.fdopen(fd, "wb") as f:
        f.write(raw)
      require(read(root, tmp) == raw, "draft failed readback")
      if previous:
        require(digest(read(root, name)) == previous, "draft changed while editing")
        os.replace(tmp, name, src_dir_fd=root, dst_dir_fd=root)
      else:
        os.link(tmp, name, src_dir_fd=root, dst_dir_fd=root, follow_symlinks=False)
    finally:
      try:
        os.unlink(tmp, dir_fd=root)
      except FileNotFoundError:
        pass
    require(read(root, name) == raw, "destination failed readback")
    return {"sha": digest(raw), "rows": counts, "blank_cells": blanks}
