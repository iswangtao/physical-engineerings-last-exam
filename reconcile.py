"""Read-only comparison of grouped records in a single task workspace."""
import inspect
import json
import shlex
from sheet_reader import read_table


def compare(left, right, tolerance):
  from decimal import Decimal, InvalidOperation, localcontext
  import json
  import re
  import resource
  for key, cap in ((resource.RLIMIT_AS, 448 << 20), (resource.RLIMIT_CPU, 18)):
    soft, hard = resource.getrlimit(key)
    if soft == resource.RLIM_INFINITY or soft > cap:
      resource.setrlimit(key, (cap, hard))

  def short(value, limit=150):
    return json.dumps(value, ensure_ascii=False)[:limit]

  def amount(value):
    value = value.strip()
    if len(value) > 80 or not re.fullmatch(
        r"[+-]?(?:\d+(?:\.\d*)?|\.\d+|\d{1,3}(?:,\d{3})+(?:\.\d+)?)(?:[eE][+-]?\d{1,2})?",
        value, re.ASCII):
      raise ValueError("expected decimal numbers in consistent units")
    return Decimal(value.replace(",", ""))

  def group(label, spec):
    keys, values = spec["keys"], spec.get("values", [])
    columns, rows, warnings = read_table(spec)
    for note in warnings:
      print(f"{label} WARNING {short(note, 265)}")
    if not rows:
      raise ValueError(f"{label} contains no data rows")
    if any(k not in columns for k in keys + values):
      missing = [k for k in keys + values if k not in columns]
      raise ValueError(f"{label} missing {short(missing)}. Available headers {short(columns, 540)}")
    by = [columns.index(k) for k in keys]
    terms = [columns.index(v) for v in values]
    groups = {}
    for index, cells in rows:
      key = tuple(cells[c] for c in by)
      if not all(v.strip() for v in key):
        raise ValueError(f"{label} blank key on row {index}. Check formulas or missing cells")
      contribution = Decimal(1)
      for c in terms:
        try:
          contribution *= amount(cells[c])
        except (ValueError, InvalidOperation) as exc:
          raise ValueError(
              f"{label} invalid amount at row {index}, column {short(columns[c])}. "
              "Check units, currency symbols, formulas and missing cells") from exc
      n, total, first = groups.get(key, (0, Decimal(0), index))
      groups[key] = n + 1, total + contribution, first
    duplicates = sum(count > 1 for count, _, _ in groups.values())
    print(f"{label} rows={len(rows)} groups={len(groups)} repeated keys={duplicates}")
    shown = 0
    for key, (count, _, index) in groups.items():
      if count > 1 and shown < 3:
        print(f"{label} {short(key)} rows={count}, first row {index}")
        shown += 1
    return groups

  try:
    with localcontext() as ctx:
      ctx.prec = 768
      threshold = amount(str(tolerance))
      if threshold < 0:
        raise ValueError("tolerance must be nonnegative")
      a, b = group("left", left), group("right", right)
      examples = []
      total = [0, 0, 0]
      for key in dict.fromkeys((*a, *b)):
        if key not in a or key not in b:
          side = "left" if key in a else "right"
          total[0 if key in a else 1] += 1
          if len(examples) < 8:
            examples.append(f"{short(key)} only in {side}, first row {(a if key in a else b)[key][2]}")
        elif abs(a[key][1] - b[key][1]) > threshold:
          total[2] += 1
          if len(examples) < 8:
            examples.append(f"{short(key)} left={a[key][1]} right={b[key][1]} "
                            f"first rows {a[key][2]},{b[key][2]}")
      mode = "sum of products" if left.get("values") else "row count"
      print(f"{mode} by exact key, left only={total[0]} right only={total[1]} "
            f"unequal={total[2]} abs tolerance={threshold}")
      for line in examples:
        print(line[:530])
      print("Compare units, unrounded source values and individual items. Group totals can hide offsetting errors.")
      return 0
  except (ValueError, ArithmeticError, MemoryError) as exc:
    print(f"error: {str(exc)[:900] or type(exc).__name__}")
    return 1


def build_command(left, right, tolerance=0):
  for spec in (left, right):
    if (not isinstance(spec, dict) or not isinstance(spec.get("path"), str)
        or not spec["path"] or set(spec) - {"path", "member", "sheet", "header", "keys", "values"}):
      raise ValueError("specify path, keys, optional values, member, sheet and header")
    for name in ("member", "sheet"):
      if name in spec and not isinstance(spec[name], str):
        raise ValueError(f"{name} must be a string")
    for name, lo, hi in (("keys", 1, 6), ("values", 0, 2)):
      fields = spec.get(name, [])
      if (not isinstance(fields, list) or not lo <= len(fields) <= hi
          or not all(isinstance(f, str) and 0 < len(f) <= 256 for f in fields)):
        raise ValueError(f"require {lo} to {hi} {name} headers")
  if len(left["keys"]) != len(right["keys"]):
    raise ValueError("use the same number of key columns")
  if bool(left.get("values")) != bool(right.get("values")):
    raise ValueError("provide values on both sides or omit both to compare row counts")
  if type(tolerance) not in (int, float) or not 0 <= tolerance < 1e40:
    raise ValueError("require a finite nonnegative tolerance")
  payload = json.dumps([left, right, tolerance], allow_nan=False)
  if len(payload) > 12000:
    raise ValueError("table specs too long")
  program = "import json\n" + inspect.getsource(read_table) + "\n" + inspect.getsource(compare)
  program += f"\nraise SystemExit(compare(*json.loads({payload!a})))"
  return "python3 -IBS -c " + shlex.quote(program)
