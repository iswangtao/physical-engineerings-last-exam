"""Read ZIP member declarations from a task brief, without opening project files."""

import re


_SECTION = re.compile(
    r"^(?:deliverables?|outputs?|submission (?:files|requirements)|"
    r"(?:zip|archive) (?:contents|members)|what .{0,40}?(?:deliver|submit|produce))\b",
    re.I)
_ZIP = re.compile(r"(?:[\w.-]+\.zip|\bzip(?: archive| file)?)\b", re.I)
_ACTION = re.compile(
    r"\b(?:write|produce|submit|deliver|return|save|create|provide|hand back|"
    r"package|send|export|make|build|final deliverable|deliverables?)\b", re.I)
_SOURCE = re.compile(
    r"\b(?:from|read|given|based on|using|use|open|extract|input|source|"
    r"supplied|provided|examples?|samples?|do not|don't)\b", re.I)
_REFERENCES = re.compile(
    r"^(?:source|input|template|example|reference|sample)s?(?: files?| materials?)?\s*:$", re.I)
_GIVEN = re.compile(
    r"^\s*(?:[-—:]+\s*)?(?:is\s+)?(?:a |an |the )?"
    r"(?:given|supplied|provided|input|source file|template|example)\b", re.I)
_CONTENT = re.compile(
    r"(?:\.zip|\bzip(?: file)?|\barchive)\b[`\x22', ]*(?:\([^)]{1,100}\) *)?"
    r"(?:contain(?:ing|s)?|includ(?:ing|es?)|must (?:contain|include)|with)\b"
    r"(?: at (?:its|the) root)?[ :]*(.*)", re.I)
_FILE_TABLE = re.compile(
    r"^\|\s*(?:(?:archive|zip|output|required)\s+)?(?:file(?: ?name)?|member|path)s?\s*\|", re.I)
_VARIABLE = re.compile(r"\b(\w+)\s+in\s*\{([\w ,.-]{1,150})\}")
_ITEM = re.compile(r"^(?:[-+*]|\d+[.)])\s+(.+)")
_SOFT = re.compile(
    r"^(?:either|one of)\b|\b(?:optional(?:ly)?|if (?:needed|required|applicable|available)"
    r"|if any|as needed|may include|only if|not required)\b", re.I)
_NAME = re.compile(
    r"(?:`([^`]{1,255})`|\x22([^\x22]{1,255})\x22|"
    r"([\w./-]+\.[a-zA-Z][\w-]{0,12}|[\w./-]+/)(?![\w/-]))")
_PATH = re.compile(r"[\w*?{<\[][\w .(){}<>*?\[\]-]*")


def _lines(brief):
  """Ignore code examples and heavily indented continuations."""
  fence = None
  for raw in brief.splitlines():
    line = raw[:2048].strip()
    if line.startswith(("```", "~~~")):
      if not fence:
        fence = line[:3]
      elif fence == line[:3]:
        fence = None
      continue
    if fence or not line or len(raw) - len(raw.lstrip()) > 3:
      continue
    yield len(raw) - len(raw.lstrip()), line.replace("**", "")


def _output(prefix):
  actions = list(_ACTION.finditer(prefix))
  if not actions:
    return False
  action = actions[-1]
  return not (_SOURCE.search(prefix[action.end():])
              or re.search(r"\b(?:do not|don't|never)\s*$", prefix[:action.start()], re.I))


def _targets(lines):
  targets = set()
  delivery = False
  for _, line in lines:
    if line.startswith("#"):
      delivery = bool(_SECTION.match(line.lstrip("# ")) and not _SOURCE.search(line))
    for match in _ZIP.finditer(line):
      prefix = line[max(0, match.start() - 200):match.start()]
      if _output(prefix) or (delivery and _CONTENT.search(line) and not _SOURCE.search(prefix)):
        targets.add(match[0].lower())
  return targets


def _declarations(lines):
  """Yield list entries and filename cells in delivery sections only."""
  level = 0
  table = in_member = optional = False
  indent = None
  for spaces, line in lines:
    heading = re.match(r"^(#{1,6})\s+(.+)", line)
    if heading:
      table = in_member = optional = False
      indent = None
      title = heading[2]
      if _SECTION.match(title) and not _SOURCE.search(title):
        level = len(heading[1])
      elif level and len(heading[1]) > level and _ITEM.match(title):
        in_member = True
        yield _ITEM.match(title)[1]
        continue
      else:
        level = 0
      line = title
    contents = _CONTENT.search(line)
    if contents and (_output(line[:contents.start()]) or (
        level and not _SOURCE.search(line[:contents.start()]))):
      level = level or 1
      table = in_member = optional = False
      indent = None
      yield contents[1]
      continue
    if not level or in_member:
      continue
    if _REFERENCES.match(line):
      level = 0
      continue
    if re.match(r"^(?:optional|required)(?: files?| items?| members?)?\s*:$", line, re.I):
      optional = line.lower().startswith("optional")
      continue
    if line.startswith("|"):
      if _FILE_TABLE.match(line):
        table = True
      elif table:
        cell = line.strip("| ").split("|", 1)[0].strip()
        yield cell + (" (optional)" if optional or _SOFT.search(line) else "")
      continue
    table = False
    item = _ITEM.match(line)
    if item and (indent is None or spaces <= indent):
      indent = spaces
      yield item[1] + (" (optional)" if optional else "")
    elif _VARIABLE.search(line):
      yield line


def _valid(name):
  parts = name.removesuffix("/").split("/")
  return (all(_PATH.fullmatch(p) and not p.endswith((" ", ".")) for p in parts)
          and (name.endswith("/") or re.search(r"\.[a-zA-Z][\w-]{0,12}$", parts[-1]))
          and not name.lower().endswith(".zip"))


def _names(text):
  """Stop at descriptive prose so template and source references stay out."""
  if not _NAME.match(text):
    label = re.match(r"(?:optional(?:ly)?\s*[:,-]?\s*|(?:either |one of )|"
                     r"[\w -]{1,60}\s+\((?=`[^\n]+\bor\b))", text, re.I)
    if not label:
      return [], False
    text = text[label.end():]
  names = []
  choice = False
  while len(names) < 40:
    match = _NAME.match(text)
    if not match:
      break
    name = match[match.lastindex]
    if names and re.fullmatch(r"\.[a-zA-Z]\w{0,12}", name):
      name = names[0].rsplit(".", 1)[0] + name
    if not _valid(name):
      break
    rest = text[match.end():]
    if _GIVEN.match(rest):
      break
    names.append(name)
    sep = re.match(r"\s*(?:,\s*(?:(?:and|or)\s+)?|(?:and|or)\s+|/\s*)", rest, re.I)
    if not sep:
      break
    choice |= "or" in sep[0].lower() or "/" in sep[0]
    text = rest[sep.end():]
  return names, choice


def plan(brief):
  """Return relative ZIP paths for checks and separate, nonbinding review notes."""
  result = {"required": [], "advisory": []}
  lines = list(_lines(brief))
  targets = _targets(lines)
  if not targets:
    return result
  multiple = sum(t.endswith(".zip") for t in targets) > 1
  if not multiple:
    prefixes = re.findall(
        r"\b(?:a |one )?leading\s+[`\x22']?([\w-][\w.-]{0,99}/)[`\x22']?\s+"
        r"(?:directory|folder)\s+(?:in|inside)\s+the\s+(?:archive|zip)\s+"
        r"is\s+(?:tolerated|accepted|permitted|allowed)\b",
        " ".join(line for _, line in lines), re.I)
    if prefixes:
      result["prefixes"] = prefixes[:4]
  variables = {}
  uncertain = set()
  for text in _declarations(lines):
    for key, values in _VARIABLE.findall(text):
      variables[key] = values.strip()
    names, choice = _names(text)
    if not names:
      continue
    if len(names) > 1 and choice:
      uncertain.update(names)
      note = "Choose one of " + ", ".join(names)
      result["advisory"].append(note[:400])
      continue
    for name in names:
      var = next((token for token in re.split(r"[\W_]+", name)
                  if token in variables), None)
      if name.endswith("/"):
        ext = re.search(r"`(\.[a-zA-Z]\w{0,12})`", text)
        note = "Verify files under " + name + (" (*" + ext[1] + ")" if ext else "")
      elif var:
        note = f"Expand {name} for {var} in {{{variables[var]}}}"
      elif re.search(r"[{}<>*?\[\]]", name):
        note = "Verify pattern " + name
      elif multiple or choice or _SOFT.search(text):
        note = "Check whether to include " + name
      else:
        result["required"].append(name)
        continue
      uncertain.add(name)
      result["advisory"].append(note)
  result["required"] = [name for name in result["required"] if name not in uncertain]
  return {key: list(dict.fromkeys(values))[:200] for key, values in result.items()}


def flat_options(brief, manifest):
  """Resolve only a mandatory same-stem report or a bounded, explicit 'for each' list."""
  notes = manifest.get("advisory", [])
  required = manifest.get("required", [])
  if not notes or not required or manifest.get("prefixes"):
    return manifest
  lines = list(_lines(brief))
  if len([t for t in _targets(lines) if t.endswith(".zip")]) != 1:
    return manifest
  if len(notes) == 1 and notes[0].startswith("Choose one of "):
    names = notes[0][len("Choose one of "):].split(", ")
    stems = {n.rsplit(".", 1)[0] for n in names}
    if (not 2 <= len(names) <= 3 or len(stems) != 1
        or len(set(names)) != len(names) or set(required).intersection(names)
        or not all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,93}\.(?:md|pdf|docx)", n)
                   for n in names)):
      return manifest
    declared = [s for s in _declarations(lines) if _names(s) == (names, True)]
    if (len(declared) != 1 or _SOFT.search(declared[0])
        or not re.match(r"(?i)^[\w -]{0,44}\breport\s+\(`[\w.-]+\.(?:md|pdf|docx)`"
                        r"(?:,\s*`[\w.-]*\.(?:md|pdf|docx)`)?\s*,?\s+or\s+"
                        r"`[\w.-]*\.(?:md|pdf|docx)`\)", declared[0])
        or not any(re.search(r"(?i)\band (?:the |a )?report at (?:the )?(?:zip|archive) root\b", s)
                   and _CONTENT.search(s) and not _SOFT.search(s) for _, s in lines)):
      return manifest
    return {**manifest, "alternatives": names}
  extra = []
  for note in notes:
    match = re.fullmatch(r"Expand ([\w.-]+) for ([A-Za-z]\w{0,15}) in \{([\w ,.-]{1,150})\}", note)
    if not match:
      return manifest
    filename, variable, labels = match.groups()
    stem, dot, ext = filename.rpartition(".")
    values = [x.strip() for x in labels.split(",")]
    parts = stem.split("_")
    if (not dot or parts.count(variable) != 1 or not 2 <= len(values) <= 12
        or not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,30}", x) for x in values)
        or len(set(x.casefold() for x in values)) != len(values)):
      return manifest
    declarations = [s for s in _declarations(lines) if filename in _names(s)[0]]
    choices = {v.strip() for _, s in lines for k, v in _VARIABLE.findall(s) if k == variable}
    if (len(declarations) != 1 or _SOFT.search(declarations[0]) or _names(declarations[0])[1]
        or choices != {labels}
        or not any(_CONTENT.search(s) and not _SOFT.search(s)
                   and re.search(r"\bfor each\b", s, re.I) and (variable, labels) in _VARIABLE.findall(s)
                   for _, s in lines)):
      return manifest
    extra.extend("_".join(value if p == variable else p for p in parts) + "." + ext
                 for value in values)
  names = required + extra
  if len(names) > 32 or len({n.casefold() for n in names}) != len(names):
    return manifest
  return {**manifest, "required": names, "advisory": []}
