"""Separate a requested file name from its location and any service obligations."""
import re


_WORD = r"(?:Microsoft\s+)?Word\s+(?:document|memo(?:randum)?|letter|report|note|file)"
_REQUEST = re.compile(
    r"\b(?:give|provide|return|prepare|submit|write|deliver|draft|produce|save)\s+"
    r"(?:(?:me|us|it|as|your|the|a|an|one|single|final|new|work|response|answer|"
    r"report|this|reply|to|her|him|memo|letter|document)\s+){0,10}" + _WORD + r"\b", re.I)
_NAMED = re.compile(
    r"\s+(?:named|called)\s+(?:[`\x22'](?P<quoted>[\w][\w .()-]{0,180}\.doc[xm]?)[`\x22']"
    r"|(?P<plain>[\w][\w.()-]{0,180}\.doc[xm]?))(?=$|[\s,.):;])", re.I)
_SERVICE = (
    ("document filing", re.compile(
        r"\b(?:file[d]?|upload(?:ed)?|deposit(?:ed)?|place[d]?|save[d]?)\s+"
        r"[^.!?\n]{0,140}?\b(?:document (?:store|library|repository)|records system)\b", re.I)),
    ("work package", re.compile(
        r"\b(?:open|create|raise|log|update)\s+(?:(?:a|an|one|the|new|single|existing)\s+){0,3}"
        r"work\s+packages?\b", re.I)),
    ("case records", re.compile(
        r"\b(?:record|log|enter|update)\s+[^.!?\n]{0,85}?\b(?:on|in|to)\s+"
        r"(?:the\s+)?(?:[\w’']+\s+){0,3}case(?:\s+tracking)?\b", re.I)),
    ("case status", re.compile(r"\bclose\s+(?:the|this|that|each)\s+case\b", re.I)),
)
_SKIP = re.compile(
    r"\b(?:not|never|don't|cannot|mustn't|avoid|without|may|optionally|optional|"
    r"example|instead of|no need to|how to|whether to|only if asked to)\b[^.!?;\n]{0,40}$", re.I)


def infer(brief):
  """Return advisory review topics. A service mention never licenses a write."""
  text = re.sub(r"(?ms)^ *(```|~~~).*?^ *\1[^\n]*", "", brief)
  text = re.sub(r"(?m)^\s*>[^\n]*", "", text).replace("**", "")
  text = re.sub(r"\s+", " ", text)

  def requested(pattern):
    for match in pattern.finditer(text):
      if not _SKIP.search(text[max(0, match.start()-90):match.start()]):
        yield match

  word = False
  names = []
  for item in requested(_REQUEST):
    tail = text[item.end():]
    if re.match(r"\s*(?:or\b|/|\(optional\)|template\b)", tail, re.I):
      continue
    word = True
    match = _NAMED.match(tail)
    if match:
      name = match["plain"] or match["quoted"]
      if name not in names and len(names)<3:
        names.append(name)
  services = [label for label,pattern in _SERVICE if next(requested(pattern), None)]
  return {"word":word, "names":names, "services":services}


def advice(review):
  notes = []
  if review["names"]:
    notes.append("Requested document name(s): " + ", ".join(review["names"]) +
                 ". Confirm where the brief requires each one. Reopen the saved document there.")
  if review["services"]:
    notes.append("Review the requested service work (" + ", ".join(review["services"]) +
                 ") separately from local files. Use only the task's own tools and records. "
                 "Check existing items, authority and prerequisites before any change. "
                 "Read back identifiers and status. Do not duplicate objects or assume closure is allowed.")
  return " ".join(notes)
