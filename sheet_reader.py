def read_table(spec):
  """Return exact headers, (source row, strings) pairs and calculation notes."""
  import csv, io, os, re, stat, struct, zipfile, zlib
  from contextlib import contextmanager
  from pathlib import Path
  from xml.etree import ElementTree as ET

  def check(ok, message):
    if not ok:
      raise ValueError(message)

  def safe(name):
    parts = name.split("/")
    blocked = (r"(?:^|[\W_])(?:tests?|testing|verifiers?|graders?|grading|evals?|"
               r"evaluation|oracle|rubrics?|scoring|scorers?|scores?|answers?|"
               r"ground[ _-]?truth|hidden|__pycache__|secrets?|keys?|passwords?|passwd|credentials?|"
               r"tokens?|api[ _-]?keys?|private|oauth|auth|ssh|login|env|cookies?|"
               r"config|id[ _-](?:rsa|ed25519))(?:[\W_]|$)")
    check(len(name) <= 1024 and len(parts) <= 32 and all(
        re.fullmatch(r"\w[\w .()-]{0,254}", p) and not p.endswith((" ", "."))
        and not re.search(blocked, p, re.I) for p in parts), "unsafe project path")

  def source(path):
    root = Path.cwd()
    if root == Path("/"):
      roots = (Path("/filesystem"), Path("/app/files"), Path("/workspace"))
      root = next((p for p in roots if p in path.parents), None)
      check(root, "specify an absolute project path")
    if path.is_absolute():
      path = path.relative_to(root)
    safe(str(path))
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
      for i, part in enumerate(path.parts):
        flags = os.O_NONBLOCK if i == len(path.parts)-1 else os.O_DIRECTORY
        child = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | flags, dir_fd=fd)
        os.close(fd)
        fd = child
      info = os.fstat(fd)
      check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "require a regular file without links")
      with os.fdopen(fd, "rb", closefd=False) as f:
        raw = f.read((32 << 20)+1)
      check(len(raw) == info.st_size <= 32 << 20, "input changed or exceeds 32 MiB")
      return raw
    finally:
      os.close(fd)

  @contextmanager
  def archive(raw):
    check(raw.count(b"PK\x01\x02") <= 2048, "too many archive entries")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
      members = set(z.namelist())
      check(len(members) == len(z.infolist()) <= 2048, "duplicate or excessive ZIP entries")
      check(sum(i.file_size for i in z.infolist()) <= 96 << 20, "archive exceeds 96 MiB")

      def get(name):
        check(name in members, f"missing member {name!r}")
        info = z.getinfo(name)
        check(info.orig_filename == name, "ambiguous member name")
        check(stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
              and not info.is_dir(), "ZIP member must be a regular file")
        size, packed = info.file_size, info.compress_size
        check(size <= 16 << 20 and packed <= 32 << 20, "member exceeds size limit")
        # Bound the actual stream even if directory lengths understate expansion.
        pos = info.header_offset
        flags, method, crc, c, u, n, e = struct.unpack_from("<HH4xIIIHH", raw, pos+6)
        check(not flags & 1 and flags == info.flag_bits and method == info.compress_type
              and method in (0, 8), "expected stored or deflated, unencrypted ZIP")
        if not flags & 8:
          check(crc == info.CRC and c in (packed, 0xffffffff) and u in (size, 0xffffffff),
                "ZIP header mismatch")
        with z.open(info):
          pass
        pos += 30+n+e
        data = raw[pos:pos+packed]
        if method == 8:
          dec = zlib.decompressobj(-15)
          data = dec.decompress(data, size+1)
          check(dec.eof and not dec.unused_data, "ZIP stream size mismatch")
        check(len(data) == size and zlib.crc32(data) == info.CRC, "ZIP length or CRC mismatch")
        return data

      yield get, members

  warnings, issues = [], {}

  def workbook(get, members, sheet):
    def xml(name):
      data = get(name)
      check(not any(s in data for s in (b"\0", b"<!DOCTYPE", b"<!ENTITY")), "unsupported XML")
      return data

    def text(cell):
      return "".join(t.text or "" for t in cell.findall("{*}t") + cell.findall("{*}r/{*}t"))

    book = ET.fromstring(xml("xl/workbook.xml"))
    sheets = book.findall("{*}sheets/{*}sheet")
    choices = [s for s in sheets if s.get("state", "visible") == "visible"
               and (sheet is None or s.get("name") == sheet)]
    check(choices, "no matching visible sheet")
    selected = choices[0]
    if sheet is None and len(sheets) > 1:
      warnings.append(f"Using first visible sheet {selected.get('name')!r}")
    rid = next((v for k, v in selected.items() if k.endswith("}id")), None)
    rels = ET.fromstring(xml("xl/_rels/workbook.xml.rels"))
    links = [r.get("Target") for r in rels if rid and r.get("Id") == rid
             and r.get("TargetMode", "Internal") == "Internal"]
    check(len(links) == 1 and links[0], "missing or ambiguous worksheet link")
    name = links[0][1:] if links[0].startswith("/") else "xl/" + links[0]
    safe(name)
    check(name.startswith("xl/worksheets/") and name.endswith(".xml"), "bad sheet target")
    strings = []
    if "xl/sharedStrings.xml" in members:
      strings = [text(x) for x in ET.fromstring(xml("xl/sharedStrings.xml"))]
    last = 0
    for _, row in ET.iterparse(io.BytesIO(xml(name))):
      if row.tag.split("}")[-1] != "row":
        continue
      index = int(row.get("r", last+1))
      check(last < index <= 1048576, "invalid source row order")
      last = index
      values = []
      for cell in row.findall("{*}c"):
        ref = cell.get("r")
        col = len(values)+1
        if ref:
          match = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", ref)
          check(match and int(match[2]) == index, "bad cell address")
          col = 0
          for letter in match[1]:
            col = col*26 + ord(letter)-64
        check(len(values) < col <= 256, "columns unordered or exceed 256")
        values.extend([""] * (col-len(values)-1))
        value = cell.findtext("{*}v", "")
        kind = cell.get("t")
        formula = cell.find("{*}f") is not None
        if kind == "e" or formula:
          reason = ("error cells left blank" if kind == "e" else
                    "cached formulas, not recalculated" if value else "uncached formulas left blank")
          issues.setdefault(reason, []).append(ref or f"R{index}C{col}")
          if kind == "e" or not value:
            values.append("")
            continue
        if kind == "s":
          check(value.isdigit() and int(value) < len(strings), "invalid shared string index")
          value = strings[int(value)]
        elif kind == "inlineStr":
          value = text(cell.find("{*}is")) if cell.find("{*}is") is not None else ""
        values.append(value)
      row.clear()
      yield index, values

  def csv_rows(data, ext):
    check(b"\0" not in data, "binary data in text table")
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""),
                        delimiter="," if ext == ".csv" else "\t", strict=True)
    index = 1
    for row in reader:
      yield index, row
      index = reader.line_num+1

  def collect(records, header):
    columns, rows = None, []
    count = chars = 0
    for n, (index, values) in enumerate(records, 1):
      check(n <= 50001 and len(values) <= 256, "table exceeds 50001 rows or 256 columns")
      chars += sum(map(len, values))
      check(chars <= 8000000 and all(len(v) <= 65536 for v in values), "excessive table text")
      if index < header:
        continue
      if columns is None:
        check(index == header and values and all(x.strip() for x in values)
              and len(set(values)) == len(values), "missing, blank or duplicate headers")
        columns = values
      elif values:
        check(not any(values[len(columns):]), f"row {index} extends beyond header")
        count += len(columns)
        check(count <= 500000, "table exceeds 500000 cells")
        rows.append((index, values[:len(columns)] + [""] * (len(columns)-len(values))))
    check(columns, "missing header row")
    for reason, refs in issues.items():
      warnings.append(f"{len(refs)} {reason}, examples {', '.join(refs[:4])}")
    return columns, rows, warnings

  try:
    path = Path(spec["path"])
    member, sheet, header = spec.get("member"), spec.get("sheet"), spec.get("header", 1)
    check(type(header) is int and header > 0, "header must be a positive integer")
    ext = Path(member if member is not None else path).suffix.lower()
    check(ext in (".csv", ".tsv", ".xlsx", ".xlsm"), "unsupported table extension")
    if member is not None:
      safe(member)
      check(path.suffix.lower() == ".zip", "member requires a ZIP")
      with archive(source(path)) as (get, _):
        data = get(member)
    else:
      data = source(path)
    if ext in (".csv", ".tsv"):
      check(sheet is None, "sheet is only valid for workbooks")
      return collect(csv_rows(data, ext), header)
    with archive(data) as (get, members):
      return collect(workbook(get, members, sheet), header)
  except (KeyError, OSError, TypeError, AttributeError, EOFError, csv.Error, ET.ParseError,
          RuntimeError, zipfile.BadZipFile, zlib.error, struct.error) as exc:
    raise ValueError(f"cannot read table: {exc}") from exc
