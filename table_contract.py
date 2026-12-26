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


def infer(brief, members):
  """Map an unambiguous target name to its explicit columns and row markers."""
  required = set(members)
  items = list(_ENTRY.finditer(brief))
  result, conflicts = {}, set()
  for index, match in enumerate(items):
    name = match[1]
    if name not in required or not name.lower().endswith((".csv", ".tsv")):
      continue
    end = items[index + 1].start() if index + 1 < len(items) else len(brief)
    text = " ".join(brief[match.end():min(match.end() + 3500, end)].split())
    fields = _fields(text)
    if (not 2 <= len(fields) <= 80 or len(set(fields)) != len(fields)
        or not all(_FIELD.fullmatch(key) for key in fields)
        or re.search(r"\b(?:optional|example|suggested|sample|for instance)\b|\be\.g\.",
                     text[:85].split("`", 1)[0], re.I)):
      continue
    request = {"fields": fields}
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
    if name in result and request != result[name]:
      conflicts.add(name)
    result[name] = request
  return {n: r for n, r in result.items() if n not in conflicts}
