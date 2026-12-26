"""Select short excerpts from records identified in the project inventory."""
import posixpath
import re

import workflow


# Seek a change record first. A schedule supplies identifiers, a manual supplies rules.
_KINDS = (
    r"addend(?:um|a)|amendments?|change notices?|change orders?",
    r"schedules?",
    r"criteria|manuals?",
)
_AVOID = re.compile(
    r"\b(?:output[s]?|submission[s]?|archive[s]?|superseded|obsolete|draft[s]?|"
    r"old|example[s]?|sample[s]?|template[s]?|backup[s]?|unrelated)\b", re.I)


def supporting(brief, inventory, first):
  """Use only unambiguous text sources below the opening document's directory."""
  if (inventory["partial"] or first not in inventory["files"] or not workflow._safe_name(first)
      or re.search(r"\b(?:do not|never|don't|must not|cannot|only|avoid) (?:open|read|access|consult)\b"
                   r"|\b(?:open|read|access|consult) only\b", brief, re.I)):
    return []
  root = posixpath.dirname(first)
  prefix = root + "/" if root else ""
  candidates = {}
  for path, size in inventory["files"].items():
    if (path == first or not path.startswith(prefix) or not workflow._safe_name(path)
        or not path.lower().endswith((".md", ".txt")) or not 0 < size <= 1 << 20):
      continue
    local = path[len(prefix):]
    plain = re.sub(r"[_./-]+", " ", local).lower()
    if not _AVOID.search(plain):
      candidates[path] = re.sub(r"[_./-]+", " ", posixpath.basename(local)).lower()
  records = []
  for kind in _KINDS:
    pattern = re.compile(r"\b(?:" + kind + r")\b", re.I)
    if not pattern.search(brief):
      continue
    matches = [name for name, words in candidates.items() if pattern.search(words)]
    if len(matches) == 1 and matches[0] not in records:
      records.append(matches[0])
      if len(records) == 2:
        break
  return records


def preview(page, limit):
  """Retain source line numbers. For a long table, include its first column."""
  if len(page) <= limit:
    return page
  lines = page.splitlines()
  items = []
  for line in lines:
    row = re.fullmatch(r"line (\d+): \|\s*([^|]{1,60}?)\s*\|.*\|", line)
    if row:
      items.append((row[1], row[2]))
    elif items:
      break
  summary = ""
  if (len(items) >= 5 and re.fullmatch(r":?-{2,}:?", items[1][1])
      and all(re.fullmatch(r"[\w.()/-]{1,25}", name) for _, name in items[2:])):
    summary = ("\nFirst column " + items[0][1] + " (line=value, excerpt): "
               + ", ".join(i + "=" + value for i, value in items[2:]))
    if len(summary) > limit // 2:
      summary = ""
    else:
      # Leave the project title and issue above the compact index. Full rows
      # are available through inspect_records when the solver selects an item.
      limit = min(limit, max(720, 2 * len(summary)))
  end = "\n[excerpt only, consult full record]"
  head = page[:max(0, limit-len(summary)-len(end))]
  return head.rsplit("\n", 1)[0] + summary + end
