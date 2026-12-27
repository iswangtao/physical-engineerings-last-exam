"""Recognize a small set of literal text redirects without evaluating shell input.

Call only for a model's bash tool, before adding the project directory wrapper.
An empty hint means no high-confidence match. This is not a shell sandbox.
"""
import re

from deliverables import binary_hint


_LIMIT = 128 * 1024
_WORD = re.compile(
    r"""(?P<space>[ \t]+)|(?P<op><<-|<<|>>|&&|[>|;])|"""
    r"""(?P<single>'[^']*')|(?P<double>"(?:[^"\\$\x60]|\\[nrt])*")|"""
    r"""(?P<bare>[^ \t<>&|;'"\\$\x60(){}*?\[\]]+)""")
_SEPARATORS = {"&&", ";"}
_REDIRECTS = {"<<", "<<-", ">", ">>"}


def _tokens(line):
  """Keep quoted words separate from operators. Reject expansion and compound words."""
  tokens = []
  start = 0
  adjacent = False
  while start < len(line):
    if not adjacent and line[start] == "#":
      break
    m = _WORD.match(line, start)
    if not m or len(tokens) >= 128:
      return None
    start = m.end()
    kind, raw = m.lastgroup, m[0]
    if kind == "space":
      adjacent = False
      continue
    op, quoted = kind == "op", kind in ("single", "double")
    if adjacent and (not op or tokens[-1][0].isdigit()):
      return None  # concatenation or a numbered descriptor
    tokens.append((raw[1:-1] if quoted else raw, op, quoted))
    adjacent = not op
  return tokens


def _text(words):
  if not words:
    return False
  if words[0] == "echo":
    return not any("\\" in word for word in words)
  if words[0] == "printf" and len(words) > 1:
    # More general printf formats can emit arbitrary bytes (including %b).
    fmt = re.sub(r"\\[nrt]|%[%sdi]", "", words[1])
    return "%" not in fmt and "\\" not in fmt and all("\\" not in w for w in words[2:])
  return False


def _redirect(tokens, rest):
  words, pipe, target, here = [], None, None, None
  it = iter(tokens)
  for word, op, _ in it:
    if not op:
      words.append(word)
    elif word == "|" and pipe is None and not target and words:
      pipe, words = words, []
    elif word in _REDIRECTS:
      arg = next(it, None)
      if not arg or arg[1] or not arg[0]:
        return ""
      if word.startswith("<") and not here and pipe is None:
        here = (arg[0], arg[2], word == "<<-")
      elif word.startswith(">") and target is None:
        target = arg[0]
      else:
        return ""
    else:
      return ""
  if not words:
    return ""
  tee = words[0] == "tee"
  if tee:
    paths = words[1:]
    if paths and paths[0] in ("-a", "--append"):
      paths = paths[1:]
    if paths and paths[0] == "--":
      paths = paths[1:]
    if any(p.startswith("-") for p in paths):
      return ""
    if target:
      paths = paths + [target]
  elif pipe is None and target:
    paths = [target]
  else:
    return ""
  if here:
    if (pipe or words) not in (["cat"], ["cat", "-"]) and not (tee and pipe is None):
      return ""
    marker, quoted, tabs = here
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}", marker):
      return ""
    for line in rest:
      if (line.lstrip("\t") if tabs else line) == marker:
        break
      if "%PDF-" in line or (not quoted and any(ch in line for ch in "$\x60\\")):
        return ""
    else:
      return ""
  elif not _text(pipe or words):
    return ""
  if any("%PDF-" in word for word in (pipe or words)):
    return ""
  for path in paths:
    if len(path) <= 1024 and (note := binary_hint(path)):
      return "Text redirection would write to a binary file. " + note
  return ""


def hint(command: str) -> str:
  """Check one simple command, optionally after literal mkdir/cd/set setup.

  Do not scan arbitrary script bodies or later lines of unrecognized commands.
  Skip complex quoting, escapes, substitutions, other pipelines and oversized input.
  """
  if (not isinstance(command, str) or not 0 < len(command) <= _LIMIT
      or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", command)):
    return ""
  lines = iter(command.split("\n"))
  for line in lines:
    if len(line) > 8192:
      return ""
    tokens = _tokens(line)
    if tokens is None:
      return ""
    while tokens:
      i = next((j for j, (word, op, _) in enumerate(tokens)
                if op and word in _SEPARATORS), len(tokens))
      group, tokens = tokens[:i], tokens[i + 1:]
      if not group:
        return ""
      if group[0][0] in ("mkdir", "cd", "set") and not any(t[1] for t in group):
        continue
      return _redirect(group, lines)
  return ""
