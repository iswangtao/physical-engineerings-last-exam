"""Read-only row and citation checks for engineering registers."""
import inspect
import json
import re
import shlex

from sheet_reader import read_table


def enabled(brief):
  return bool(re.search(r"(?<![a-z])registers?(?![a-z])", brief, re.I)
              and re.search(r"\b(?:clauses?|requirements?|constraints?|provisions?|citations?)\b|constraint_register", brief, re.I)
              and re.search(r"\b(?:csv|tsv|xls[xm]|workbooks?|spreadsheets?)\b", brief, re.I))


def review(headers, rows, references=None):
  """Compare register cells. Counts are events, with one earlier witness per comparison."""
  import re
  from decimal import Decimal

  aliases = {
      "document": ("document", "documentid", "documentnumber", "doc", "source", "sourcedocument"),
      "clause": ("clause", "clauseid", "clausenumber", "section", "paragraph", "locator"),
      "scope": ("scope", "appliesto", "applicability", "itemsbound", "items", "bounditems"),
      "value": ("value", "adoptedvalue", "requiredvalue"),
      "unit": ("unit", "units"),
      "requirement": ("requirement", "requirementtext"),
      "id": ("id", "reqid", "requirementid"),
      "kind": ("kind",),
  }
  names = [re.sub(r"[\W_]+", "", name.casefold()) for name in headers]
  columns, ambiguous = {}, []
  for role, labels in aliases.items():
    positions = [i for i, name in enumerate(names) if name in labels]
    if len(positions) == 1:
      columns[role] = positions[0]
    elif positions:
      ambiguous.append(role)

  limit = 12
  counts, samples = {}, {}

  def warn(code, *lines, **details):
    counts[code] = counts.get(code, 0) + 1
    group = samples.setdefault(code, [])
    if len(group) < limit:
      if lines:
        details["rows"] = list(lines)
      group.append(dict(code=code, **details))

  core = ("document", "clause", "scope", "value")
  missing = [key for key in core if key not in columns and key not in ambiguous]
  if missing or ambiguous:
    warn("unknown", reason="column mapping", missing=missing, ambiguous=ambiguous)
  can_cite = "document" in columns and "clause" in columns
  # Keep revision, requirement, kind, disposition and extra context columns distinct.
  excluded = {columns.get(k) for k in (*core, "unit", "id")}
  context = [i for i in range(len(headers)) if i not in excluded]
  scalar = re.compile(r"([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]{1,5})?)"
                      r"(?:\s*([A-Za-zµμ%°][A-Za-zµμ%°²³/·]*))?")

  def parse(value, unit):
    match = scalar.fullmatch(value) if len(value) <= 96 else None
    if not match or (match[2] and unit and unit != match[2]):
      return None, unit
    return Decimal(match[1]), unit or match[2] or ""

  citations, documents, clauses = {}, {}, {}
  first_scope, seen_scopes, ids = {}, set(), {}
  entries, first_type, first_number = {}, {}, {}
  total = 0
  for line, values in rows:
    if type(line) is not int or line <= 0 or len(values) != len(headers):
      raise ValueError("expected a positive source row and one string per header")
    total += 1
    cells = tuple(v.strip() for v in values)
    data = {key: cells[i] for key, i in columns.items()}
    doc, clause, scope, value = (data.get(k, "") for k in core)
    citation = (doc, clause)
    if doc and clause:
      citations.setdefault(citation, line)
      documents.setdefault(doc, line)
      clauses.setdefault(clause, line)
      if scope and (citation, scope) not in seen_scopes:
        if citation in first_scope:
          warn("different_scope", first_scope[citation], line)
        first_scope.setdefault(citation, line)
        seen_scopes.add((citation, scope))

    blanks = [k for k, v in data.items() if not v and k != "unit"]
    number, unit = parse(value, data.get("unit", ""))
    if number is not None and "unit" in data and not unit:
      blanks.append("unit")
    if blanks:
      warn("blank", line, fields=blanks)
    if missing or ambiguous or any(not data[k] for k in core):
      continue

    group = (citation, scope, tuple(cells[i] for i in context))
    entry = (group, unit, value if number is None else number)
    if data.get("id"):
      earlier, prior = ids.setdefault(data["id"], (line, entry))
      if prior != entry:
        warn("id_reused", earlier, line)
    if entry in entries:
      warn("duplicate", entries[entry], line)
      continue
    entries[entry] = line

    # A different unit or free text cannot establish a numerical disagreement.
    signature = (number is not None, unit)
    earlier, prior = first_type.setdefault(group, (line, signature))
    if earlier != line and (number is None or (prior != signature and (group, unit) not in first_number)):
      warn("unknown", earlier, line, reason="compare text or units")
    if number is not None:
      earlier = first_number.setdefault((group, unit), line)
      if earlier != line:
        if any(k != "id" for k in blanks):
          warn("unknown", earlier, line, reason="incomplete fields")
        else:
          warn("possible_conflict", earlier, line)

  if not total:
    warn("empty_table")
  result = {"rows": total, "counts": counts,
            "note": "Cell checks only. Verify source text, revisions, units and applicability separately."}
  if references is not None:
    if not isinstance(references, (list, tuple)):
      raise ValueError("references must be a list of document and clause pairs")
    stats = {"listed": len(references), "exact": 0, "unseen": 0, "unknown": 0}
    for index, ref in enumerate(references, 1):
      pair = tuple(ref.get(k) for k in ("document", "clause")) if isinstance(ref, dict) else ()
      if not can_cite or not pair or not all(isinstance(x, str) and x.strip() for x in pair):
        stats["unknown"] += 1
        warn("unknown", reference=index, reason="incomplete reference or columns")
        continue
      doc, clause = (x.strip() for x in pair)
      if (doc, clause) in citations:
        stats["exact"] += 1
      else:
        stats["unseen"] += 1
        related = {}
        if doc in documents:
          related["same_document_row"] = documents[doc]
        if clause in clauses:
          related["same_clause_row"] = clauses[clause]
        warn("no_exact_pair", reference=index, **related)
    result["references"] = stats

  # Sample each category before showing a second example of any one category.
  shown = [group[i] for i in range(limit) for group in samples.values() if i < len(group)][:limit]
  result.update(warnings=shown, omitted=sum(counts.values()) - len(shown))
  return result


def check(spec, references):
  import resource
  for key, cap in ((resource.RLIMIT_AS, 448 << 20), (resource.RLIMIT_CPU, 18)):
    soft, hard = resource.getrlimit(key)
    if soft == resource.RLIM_INFINITY or soft > cap:
      resource.setrlimit(key, (cap, hard))
  try:
    headers, rows, notes = read_table(spec)
    result = review(headers, rows, references)
    result["read_notes"] = [str(n)[:240] for n in notes]
    print(json.dumps(result, allow_nan=False))
    return 0
  except (ValueError, ArithmeticError, MemoryError) as exc:
    print("error", json.dumps(str(exc)[:400] or type(exc).__name__))
    return 1


def build_command(path, member=None, sheet=None, header=1, references=None):
  spec = {"path": path, "header": header}
  for key, value in (("member", member), ("sheet", sheet)):
    if value is not None:
      spec[key] = value
  if type(header) is not int or not 1 <= header <= 1048576:
    raise ValueError("use a positive header row")
  for k, v in spec.items():
    if k != "header" and (not isinstance(v, str) or not v.strip() or len(v) > 1024):
      raise ValueError("expected a nonempty string for " + k)
  if references is not None:
    if not isinstance(references, list) or len(references) > 64:
      raise ValueError("provide a list of at most 64 citations")
    for ref in references:
      if (not isinstance(ref, dict) or set(ref) != {"document", "clause"}
          or not all(isinstance(v, str) and v.strip() and len(v) <= 256 for v in ref.values())):
        raise ValueError("each citation requires document and clause strings")
  payload = json.dumps([spec, references], allow_nan=False)
  if len(payload) > 16000:
    raise ValueError("too many characters in register arguments")
  program = "import json\n" + "\n".join(inspect.getsource(f) for f in (read_table, review, check))
  program += f"\nraise SystemExit(check(*json.loads({payload!a})))"
  return "python3 -IBS -c " + shlex.quote(program)
