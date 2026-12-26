"""Preflight axis-aligned envelopes and line coverage from a project JSON file.

All coordinates use the same origin and millimetres. Example input:
{"unit":"mm","tolerance_mm":0,"ignore_same_net":false,
 "boxes":[{"name":"pipe","lo":[0,0,0],"hi":[100,5,5],"net":"P"}],
 "targets":[{"name":"row","start":[0,10,2],"end":[150,10,2],
             "net":"P","pad_mm":[0,5,0]}]}

An unassigned box represents an obstacle. An unfiltered target uses every box.
A pad expands both faces per axis. For an x-run with a lateral y allowance,
leave the x and z pads zero. Measure coverage along the original segment.
"""

import inspect
import shlex


def build_command(path: str) -> str:
  """Build a read-only Python 3.9+ command for the task working directory."""
  if not isinstance(path, str) or not path or len(path) > 4096 or "\x00" in path:
    raise ValueError("pass the path of a project JSON file")
  program = inspect.getsource(_run) + f"\nraise SystemExit(_run({str(path)!a}))"
  return "python3 -IBS -c " + shlex.quote(program)


def _run(path):
  import heapq
  import itertools
  import json
  import math
  import os
  from pathlib import Path
  import re
  import stat

  def read_input():
    root, file = Path.cwd(), Path(path)
    if root == Path("/"):
      roots = (Path("/app/files"), Path("/filesystem"), Path("/workspace"))
      root = next((p for p in roots if p in file.parents), None)
      if root is None:
        raise ValueError("specify an absolute project path")
    if file.is_absolute():
      file = file.relative_to(root)
    blocked = (r"(^|[_.-])(tests?|verifier|grader|grading|eval|evaluation|oracle|"
               r"rubric|scorer|scores?|answers?|ground_truth)([_.-]|$)")
    if (file.suffix.lower() != ".json" or len(file.parts) > 32 or any(
        p.startswith(".") or re.search(blocked, p.casefold()) for p in file.parts
    )):
      raise ValueError("choose a visible project JSON file outside evaluation folders")
    # Traverse using directory handles. Never follow links or block on a pipe.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
      for i, part in enumerate(file.parts):
        flags = os.O_DIRECTORY if i < len(file.parts) - 1 else os.O_NONBLOCK
        child = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | flags, dir_fd=fd)
        os.close(fd)
        fd = child
      info = os.fstat(fd)
      if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("expected a regular file without links")
      with os.fdopen(fd, "rb", closefd=False) as source:
        data = source.read((1 << 20) + 1)
      if len(data) > 1 << 20:
        raise ValueError("input exceeds 1 MiB")
      return json.loads(data)
    finally:
      os.close(fd)

  def number(value):
    if type(value) not in (int, float) or not abs(value) <= 1e9:
      raise ValueError("expected a finite number within +/-1e9 mm")
    return float(value)

  def vector(item, key):
    xyz = item.get(key)
    if not isinstance(xyz, list) or len(xyz) != 3:
      raise ValueError(f"expected {key}=[x,y,z]")
    return tuple(map(number, xyz))

  def entries(key, maximum, allowed):
    rows = data.get(key, [])
    if not isinstance(rows, list) or len(rows) > maximum or (key == "boxes" and not rows):
      raise ValueError(f"provide {key} as an array of up to {maximum} items")
    names = set()
    for i, row in enumerate(rows):
      try:
        if not isinstance(row, dict) or row.keys() - allowed:
          raise ValueError(f"expected an object with fields {sorted(allowed)}")
        name, net = row.get("name"), row.get("net")
        for label in [name] if net is None else [name, net]:
          if (not isinstance(label, str) or not label.strip() or
              len(label) > 48 or not label.isprintable()):
            raise ValueError("use printable names up to 48 characters")
        if name in names:
          raise ValueError("duplicate name")
        names.add(name)
        if key == "boxes":
          lo, hi = vector(row, "lo"), vector(row, "hi")
          if any(x >= y for x, y in zip(lo, hi)):
            raise ValueError("require lo < hi on all axes")
          yield name, net, lo, hi
        else:
          a, b = vector(row, "start"), vector(row, "end")
          pad = vector(row, "pad_mm") if "pad_mm" in row else (0, 0, 0)
          if a == b or min(pad) < 0:
            raise ValueError("use distinct endpoints and nonnegative pad_mm")
          yield name, net, a, b, pad
      except ValueError as exc:
        raise ValueError(f"{key}[{i}]: {exc}") from exc

  def pairs():
    # A single pass finds clashes and joins nearby same-network envelopes.
    parent = list(range(len(boxes)))

    def group(i):
      while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
      return i

    count, deepest = 0, []
    for i, j in itertools.combinations(range(len(boxes)), 2):
      a, net, lo, hi = boxes[i]
      b, other, low, high = boxes[j]
      same = net is not None and net == other
      gaps = tuple(max(x, y) - min(u, v) for x, u, y, v in zip(lo, hi, low, high))
      if same and math.hypot(*(max(0, d) for d in gaps)) <= tol:
        parent[group(i)] = group(j)
      depth = -max(gaps)
      if depth > tol and not (ignore and same):
        count += 1
        heapq.heappush(deepest, (depth, a, b, gaps))
        if len(deepest) > 12:
          heapq.heappop(deepest)
    nets = {}
    for i, (name, net, _, _) in enumerate(boxes):
      if net is not None:
        nets.setdefault(net, {}).setdefault(group(i), []).append(name)
    return count, sorted(deepest, reverse=True), nets

  def coverage(name, net, start, end, pad):
    # Clip the segment parameter to each box, then measure the union.
    spans = []
    for _, network, lo, hi in boxes:
      if net is not None and net != network:
        continue
      t0, t1 = 0.0, 1.0
      for x, y, low, high, margin in zip(start, end, lo, hi, pad):
        if x == y:
          if not low - margin <= x <= high + margin:
            break
          continue
        u, v = (low - margin - x) / (y - x), (high + margin - x) / (y - x)
        t0, t1 = max(t0, min(u, v)), min(t1, max(u, v))
        if t0 >= t1:
          break
      else:
        spans.append((t0, t1))
    cursor, gaps = 0.0, []
    for a, b in sorted(spans):
      if a > cursor:
        gaps.append((cursor, a))
      cursor = max(cursor, b)
    if cursor < 1:
      gaps.append((cursor, 1))
    length = math.dist(start, end)
    fraction = max(0.0, 1 - math.fsum(b - a for a, b in gaps))
    missing = [f"[{a*length:.8g},{b*length:.8g}]" for a, b in gaps[:4]]
    return (f"target {name!r} net={net!r} coverage={fraction:.8g} "
            f"length_mm={length:.8g} gaps={len(gaps)} "
            f"uncovered_mm={' '.join(missing) or 'none'}"
            + (" ..." if len(gaps) > 4 else ""))

  def section(lines, budget):
    for i, line in enumerate(lines):
      if len(line) > budget:
        print(f"[{len(lines) - i} more rows, narrow the input for details]")
        break
      print(line)
      budget -= len(line) + 1

  try:
    data = read_input()
    fields = {"unit", "boxes", "targets", "tolerance_mm", "ignore_same_net"}
    if not isinstance(data, dict) or data.keys() - fields or data.get("unit") != "mm":
      raise ValueError(f"expected unit='mm' and fields from {sorted(fields)}")
    tol = number(data.get("tolerance_mm", 0))
    ignore = data.get("ignore_same_net", False)
    if tol < 0 or type(ignore) is not bool:
      raise ValueError("use nonnegative tolerance_mm and boolean ignore_same_net")
    boxes = list(entries("boxes", 1000, {"name", "net", "lo", "hi"}))
    targets = list(entries("targets", 64, {"name", "net", "start", "end", "pad_mm"}))
    count, deepest, nets = pairs()
    print(f"AABB mm boxes={len(boxes)} clashes={count} tolerance_mm={tol:g} "
          f"ignore_same_net={ignore} networks={len(nets)} targets={len(targets)}")
    print("Depth = thinnest overlap > tolerance. Same-net Euclidean gap <= tolerance "
          "joins boxes, including corner contact. Uncovered distances start at target start.")
    print("Approximate envelopes can overstate collisions, connectivity and coverage. "
          "Check real shapes, clearances and ports separately.")
    for depth, a, b, gaps in deepest:
      xyz = ",".join(f"{-d:.8g}" for d in gaps)
      print(f"clash {a!r} vs {b!r} depth_mm={depth:.8g} overlap_xyz_mm=[{xyz}]")
    if count > len(deepest):
      print(f"[deepest {len(deepest)} of {count} clashes shown]")
    rows = []
    for net, groups in sorted(nets.items(), key=lambda p: -len(p[1])):
      samples = [f"{len(g)}:{g[:3]!r}" for g in list(groups.values())[:5]]
      rows.append(f"net {net!r} components={len(groups)} sizes:samples "
                  + " ".join(samples) + (" ..." if len(groups) > 5 else ""))
    section(rows, 3000)
    section([coverage(*t) for t in targets], 5500)
    return 0
  except (ValueError, OSError, RecursionError) as exc:
    print(f"error: {str(exc)[:240]}")
    return 1
