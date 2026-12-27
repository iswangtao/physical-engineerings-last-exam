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

  def example_row(headers, rows):
    """A single row of bracketed instructions may also specify one header choice."""
    if len(rows) != 1 or len(headers) < 3:
      return None
    labels, choices = 0, {}
    for heading, value in zip(headers, rows[0]):
      if not isinstance(value, str) or len(value) > 128:
        return None
      text = value.strip()
      if re.fullmatch(r"<[A-Za-z][^<>\r\n]*>", text):
        labels += 1
        continue
      options = re.fullmatch(r"([A-Za-z]{1,24}) +or +([A-Za-z]{1,24})", text, re.I)
      if not options or choices or options[1].casefold() == options[2].casefold():
        return None
      if re.sub(r"\s+", "", heading).casefold() != "/".join(options.groups()).casefold():
        return None
      choices[heading] = list(options.groups())
    return choices if labels >= 3 else None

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
      choices = example_row(headers, rows)
      if rows and choices is None:
        width = next((i for i,v in enumerate(rows[0]) if v is None), len(headers))
        require(0 < width < len(headers), "populated worksheet")
        for row in rows:
          key = row[:width]
          require(all(isinstance(x,str) and x.strip() for x in key)
                  and all(x is None for x in row[width:]) and key not in keys,
                  "only unique leading labels are supported")
          keys.append(key)
      schema[ws.title] = {"columns": headers, "keys": keys}
      if choices is not None:
        schema[ws.title]["example_choices"] = choices
    return data, wb, {"template": found[0], "sha": digest(data), "sheets": schema}

  def validate(row, columns):
    require(isinstance(row, list) and len(row) == len(columns), "expected columns " + repr(columns))
    for x in row:
      if isinstance(x, str):
        require(0 < len(x) <= 4096 and x.strip() and not x.lstrip().startswith("=")
                and not re.search(r"[\x00-\x08\x0b-\x1f]", x)
                and not re.fullmatch(r"(?i)TBD|TODO|placeholder|<[^<>]+>", x.strip()),
                "use literal data, null for blanks or an explicit formula object")
      elif isinstance(x, dict):
        require(set(x) == {"formula"} and isinstance(x["formula"], str),
                "supply a formula object with a single formula string")
      else:
        require(x is None or isinstance(x,(int,float)) and math.isfinite(x)
                and (not isinstance(x,int) or abs(x) < 10**15), "invalid cell")
    require(any(x is not None for x in row) and tuple(row) != columns, "supply data without headers")

  def formula(text, sheet, row, col):
    """Check a small arithmetic grammar and local references. Never evaluate a formula."""
    from openpyxl.utils.cell import column_index_from_string
    require(2 <= len(text) <= 512 and text[0] == "=" and text.isascii() and text.isprintable(),
            "expected a short formula starting with =")
    functions = {"SUM":(1,32), "MIN":(1,32), "MAX":(1,32), "ABS":(1,1), "ROUND":(2,2),
                 "IF":(2,3), "INDEX":(2,3), "MATCH":(2,3), "VLOOKUP":(3,4),
                 "SUMIFS":(3,31), "SUMPRODUCT":(1,16)}
    cell = r"\$?([A-Za-z]{1,2})\$?([1-9][0-9]{0,3})"
    ref = re.compile(r"(?:(?:'([A-Za-z0-9_ .-]+)'|([A-Za-z_][A-Za-z0-9_.]*))!)?"
                     + cell + "(?::" + cell + ")?")
    func = re.compile(r"([A-Za-z]+)\(")
    number = re.compile(r"[0-9]+(?:\.[0-9]+)?")
    binary = re.compile(r"<=|>=|<>|[+*/^=<>-]")
    pos, references, parts = 1, 0, 0
    def spaces():
      nonlocal pos
      while text[pos:pos+1] == " ":
        pos += 1
    def accept(token):
      nonlocal pos
      spaces()
      if text.startswith(token, pos):
        pos += len(token)
        return True
      return False
    def expression(depth):
      nonlocal pos, references, parts
      require(depth <= 12, "formula too deeply nested")
      while True:
        parts += 1
        require(parts <= 96, "too many formula terms")
        if not accept("-"):
          accept("+")
        spaces()
        if accept("("):
          expression(depth+1)
          require(accept(")"), "missing closing parenthesis")
        elif f := func.match(text, pos):
          name = f[1].upper()
          require(name in functions, "unsupported formula function")
          pos = f.end()
          count = 1
          expression(depth+1)
          while accept(","):
            expression(depth+1)
            count += 1
          lo, hi = functions[name]
          require(accept(")") and lo <= count <= hi and (name != "SUMIFS" or count % 2),
                  "invalid formula arguments")
        elif m := ref.match(text, pos):
          target = m[1] or m[2] or sheet
          require(target in info["sheets"], "unknown local worksheet")
          x1, x2 = (column_index_from_string(x.upper()) for x in (m[3], m[5] or m[3]))
          y1, y2 = int(m[4]), int(m[6] or m[4])
          require(x1 <= x2 <= len(info["sheets"][target]["columns"]) and y1 <= y2 <= 4001,
                  "cell reference outside template bounds")
          require(target != sheet or not (x1 <= col <= x2 and y1 <= row <= y2),
                  "formula refers to its own cell")
          references += 1
          pos = m.end()
        elif n := number.match(text, pos):
          pos = n.end()
        else:
          raise ValueError("use arithmetic and plain local cell references")
        spaces()
        op = binary.match(text, pos)
        if not op:
          break
        pos = op.end()
    expression(0)
    require(pos == len(text) and references, "expected arithmetic with at least one cell reference")
    return text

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
        if "example_choices" in fields:
          require(None not in row, "supply values for every field replacing the example row")
          for heading, options in fields["example_choices"].items():
            item_value = row[columns.index(heading)]
            require(isinstance(item_value, str) and item_value.casefold() in
                    {value.casefold() for value in options}, "choose one listed value for " + heading)
      ws = wb[title]
      if keys:
        width = len(keys[0])
        require(all(all(isinstance(v, str) for v in r[:width]) for r in rows),
                "preserve every template key as text")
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
          if isinstance(x, dict):
            cell.value = formula(x["formula"], title, i, j)
            require(cell.data_type == "f", "formula conversion failed")
          else:
            cell.value = x
            require(cell.data_type not in ("e", "f"), "invalid cell value")
      require(values(ws)[1:] == [tuple(x["formula"] if isinstance(x, dict) else x for x in r)
                                 for r in rows], "cell conversion failed")
    if not previous:
      require(all("example_choices" not in item or title in touched
                  for title, item in info["sheets"].items()),
              "replace every sheet containing an example row in the first write")
    buffer = io.BytesIO()
    wb.save(buffer)
    raw = buffer.getvalue()
    require(len(raw) <= 4 << 20, "use a script for large workbooks")
    saved = load_workbook(io.BytesIO(raw), keep_links=False)
    require(saved.sheetnames == original.sheetnames, "worksheet mismatch")
    counts, blanks, formulas = {}, {}, {}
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
      for a,b in zip(ws.iter_rows(), wb[title].iter_rows()):
        for x,y in zip(a,b):
          require((x.data_type == "f") == (y.data_type == "f"), "formula type changed")
          if x.data_type == "f":
            formulas[title] = formulas.get(title, 0) + 1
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
    return {"sha": digest(raw), "rows": counts, "blank_cells": blanks, "formulas": formulas}
