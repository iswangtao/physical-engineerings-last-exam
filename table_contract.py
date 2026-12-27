"""Infer explicit delimited file schemas in delivery lists. The brief has priority."""
import re

_ENTRY = re.compile(
    r"(?im)^[ \t]{0,3}(?:#{1,6}[ \t]+)?(?:[-+*|]|\d{1,3}[.)])[ \t]+(?:\*\*)?"
    r"`([^`\n]{1,255}\.[a-z0-9]{1,10})`(?:\*\*)?")
_FIELD = re.compile(r"[A-Za-z_][a-zA-Z0-9_]{0,79}")
_COMMAS = re.compile(r"`([\w ,]{1,1700})`")
_CLASS = re.compile(
    r"`([\w]+)`\s+(?:column|field)\s+(?:says which|identifies|determines|distinguishes|specifies)\b", re.I)
_MARKER = re.compile(
    r"\b(?:an? |each )?([\w-]{1,50}) row (?:carries|uses|contains|has|must carry|must use) "
    r"`([^`]{1,70})`(?: (?:and|with) `([^`]{1,70})`)?", re.I)


def header_rule(brief):
  """Only relax matching for an explicit, unambiguous header convention."""
  text = " ".join(brief.replace("**", "").replace("`", "").lower().split())
  found = set()
  pattern = (r"\b(?:csv headers|column (?:headers|names))\s+"
             r"(?:(?:are |will be )?(?:matched |compared )?)"
             r"case-?(?: and (punctuation|separator)-?)?insensitive(?:ly)?\b")
  for match in re.finditer(pattern, text):
    lead = text[max(0, match.start() - 70):match.start()]
    if re.search(r"(?:do not|never|don't|cannot|not) (?:\w+ ){0,4}$", lead):
      continue
    rest = text[match.end():match.end() + 150]
    mode = match[1] or "case"
    more = re.match(r" and (punctuation|separator)-?insensitive(?:ly)?\b", rest)
    if more:
      mode = more[1]
    if mode == "case" and re.match(
        r" and (?:_,? -|-,? _) and spaces? (?:are |is )?equivalent\b", rest):
      mode = "separator"
    if re.search(r"units? in brackets after (?:a |the )?header (?:is |are )?ignored", rest):
      mode += "+units"
    found.add(mode)
  if len(found) == 1:
    return found.pop()
  return ""


def _fields(text):
  # Only take declarations near the beginning of a file description.
  snippet = text[:2100]
  fenced = re.search(
      r"\b(?:headers?|columns?)(?:[, ]+exactly these names)?:\s*```(?:csv)?\s*"
      r"([\w, ]{3,1500})\s*```", snippet, re.I)
  if fenced:
    return [x.strip() for x in fenced[1].split(",")]
  inline = _COMMAS.search(snippet)
  if inline and "," in inline[1] and inline.start() < 170 and (
      re.search(r"(?:\bcolumns?|\bheaders?|:)\s*$", snippet[:inline.start()], re.I)
      or snippet[:inline.start()].strip(" :–—-") == ""):
    return [x.strip() for x in inline[1].split(",")]
  if snippet.startswith("|"):
    body = snippet[1:].split("|", 1)[0]
  else:
    start = re.search(r"\b(?:columns?|headers?)\s*:\s*", snippet[:190], re.I)
    if not start:
      return []
    body = snippet[start.end():]
  # Ignore unit annotations and examples in parentheses.
  body = re.sub(r"\([^()]{0,200}\)", "", body)
  items = re.match(r"\s*`\w+`(?:\s*[·,]\s*`\w+`){1,79}", body)
  return re.findall(r"`(\w+)`", items[0]) if items else []


def _choices(text, fields):
  """Literal alternatives only. Do not infer an allowed set from examples or conditional verdicts."""
  result = {}
  token = r"`[^`()\n]{1,60}`"
  series = rf"{token}(?:(?:, |/){token}){{0,10}},? or {token}(?:/{token}){{0,6}}"
  alt = re.compile(rf"`(\w+)` \(({series})\)|"
                   rf"`(\w+)` is ({series})(, compared case- and punctuation-insensitively\b|[.;])")
  seen = set()
  for m in alt.finditer(text):
    key = m[1] or m[3]
    if key not in fields:
      continue
    if key in seen:
      result.pop(key, None)
      continue
    seen.add(key)
    options = re.findall(r"`([^`]+)`", m[2] or m[4])
    if not all(re.fullmatch(r"[\w /.-]+(?::<\w+>)?|<=|>=|=|<|>", v) for v in options):
      continue
    result[key] = {"options": options, "fold": bool(m[5] and m[5].startswith(","))}
  return result


def row_rule(text, fields, markers):
  """Only interpret explicit, unconditional single-row declarations."""
  def resolve(phrase):
    key = phrase.strip().lower().replace(" ", "_")
    names = {key, key + "_id", key + "_mark"}
    if key in {"catalogue_item", "catalog_item"}:
      names.add("line_item")
    if key.endswith("_type"):
      names.add("type_mark")
    choices = [field for field in fields if field.lower() in names]
    return choices[0] if len(choices) == 1 else None

  # A row class can be required once for every distinct item in the table.
  if markers:
    if len(markers) != 1 or re.search(
        r"\b(?:optional|may|unless|except(?:ions?)?|only|if|where|example|not|at most|up to)\b", text, re.I):
      return
    column, label, value, companion = markers[0]
    found = list(_MARKER.finditer(text))
    if len(found) != 1 or found[0][2] != value or not companion:
      return
    tail = text[found[0].end():]
    phrase = re.match(r", one (?:row )?per ([a-z][a-z _-]{0,48})(?=, and (?:carries|uses|has) |[.;]|$)", tail, re.I)
    key = resolve(phrase[1]) if phrase else None
    if key and key != column:
      return dict(keys=[key], column=column, marker=value, companion=companion)
    return

  # Match only the start of a file description, optionally after its header.
  first = re.match(r"^[-—–: ]*(?:`[\w, ]{1,700}`[;:.] )?one row per ([^.;:`]{1,130})", text, re.I)
  if not first or re.match(r"[.;:] (?:unless|except(?:ions?)?|if|optional|where|multiple|duplicates?)\b",
                           text[first.end():], re.I):
    return
  phrase = re.split(r", (?:not one row per |every )", first[1], 1, re.I)[0]
  parts = re.split(r", (?:and )?| and | per ", phrase, flags=re.I)
  keys = [resolve(part) for part in parts]
  if 1 <= len(keys) <= 5 and all(keys) and len(set(keys)) == len(keys):
    return dict(keys=keys)


def infer(brief, members):
  """Map an unambiguous target name to its explicit columns and row markers."""
  required = set(members)
  convention = header_rule(brief)
  items = list(_ENTRY.finditer(brief))
  result, conflicts = {}, set()
  for index, match in enumerate(items):
    name = match[1]
    if name not in required or not name.lower().endswith((".csv", ".tsv")):
      continue
    end = items[index + 1].start() if index + 1 < len(items) else len(brief)
    section = brief[match.end():min(match.end() + 3500, end)]
    text = " ".join(section.split())
    fields = _fields(text)
    if (not 2 <= len(fields) <= 80 or len(set(fields)) != len(fields)
        or not all(_FIELD.fullmatch(key) for key in fields)
        or re.search(r"\b(?:optional|example|suggested|sample|for instance)\b|\be\.g\.",
                     text[:85].split("`", 1)[0], re.I)):
      continue
    request = {"fields": fields}
    if convention and not re.search(r"\bexactly these names\b", text[:180], re.I):
      request["header_rule"] = convention
    # File lists can have a separate paragraph on that file's columns.
    own = re.split(r"\n\s*\n\s*`[^`\n]+\.(?:csv|tsv)` ", section, 1, re.I)[0]
    sections = [" ".join(own.split())]
    for paragraph in re.split(r"\n\s*\n", brief):
      if paragraph.strip().startswith(f"`{name}` "):
        sections.append(" ".join(paragraph[:1500].split()))
    options = _choices(" ".join(sections), fields)
    if options:
      request["choices"] = options
    count = re.search(r"\b(\d{1,6}) (?:data )?rows?\. (?:columns|headers)\b", text[:190], re.I)
    if count and not re.search(r"\b(?:about|around|least|first|last|most|up to|maximum|minimum|roughly)\b",
                               text[:count.start()], re.I):
      request["rows"] = int(count[1])
    classes = list(_CLASS.finditer(text))
    if len(classes) == 1 and classes[0][1] in fields:
      markers = []
      for item in _MARKER.finditer(text, classes[0].end(), classes[0].end() + 520):
        if item[1].casefold() == item[2].strip("()[]<> ").casefold():
          markers.append([classes[0][1], item[1], item[2], item[3]])
      if markers:
        request["markers"] = markers[:8]
    rule = row_rule(text, fields, request.get("markers"))
    if rule:
      request["grouping"] = rule
    if name in result and request != result[name]:
      conflicts.add(name)
    result[name] = request
  return {n: r for n, r in result.items() if n not in conflicts}


def serialize(rows, fields, suffix):
  """Quote literal cells, preserving decimals, leading zeros and line breaks."""
  import csv
  import io

  if suffix not in (".csv", ".tsv") or not isinstance(rows, list) or not rows:
    raise ValueError("provide a nonempty array of data rows for a CSV or TSV")
  if len(rows) > 20000:
    raise ValueError("use a script for tables over 20000 rows")
  if rows[0] == fields:
    raise ValueError("omit the header, it is supplied from the brief")
  delimiter = "\t" if suffix == ".tsv" else ","
  buf = io.StringIO(newline="")
  writer = csv.writer(buf, delimiter=delimiter)
  writer.writerow(fields)
  for i, row in enumerate(rows, 1):
    if not isinstance(row, list) or len(row) != len(fields):
      raise ValueError(f"data row {i} needs {len(fields)} separate cells in order: {', '.join(fields)[:360]}")
    if not all(isinstance(c, str) and "\x00" not in c and len(c) <= 65536 for c in row):
      raise ValueError(f"data row {i} needs strings, up to 65536 characters each, without NUL")
    if not any(cell.strip() for cell in row):
      raise ValueError(f"data row {i} is empty")
    writer.writerow(row)
    if buf.tell() > 2 << 20:
      raise ValueError("use a script for tables over 2 MiB")
  text = buf.getvalue()
  if len(text.encode()) > 2 << 20:
    raise ValueError("use a script for tables over 2 MiB")
  buf.seek(0)
  reader = csv.reader(buf, delimiter=delimiter, strict=True)
  if next(reader, None) != fields or any(next(reader, None) != row for row in rows) or next(reader, None) is not None:
    raise ValueError("table readback differed from the input rows")
  return text
