"""Turn a checked list of drawing measurements into a stand-alone IFC4 script."""
import inspect
import json
import math
import re

import workflow


def destination(brief, paths, reference):
  if (not reference or len(paths) != 1 or not re.search(r"\bPython\s+script\b", brief, re.I)
      or not re.search(r"\bsys\.argv\s*\[\s*1\s*\]", brief)):
    return None
  rel = paths[0]
  if (not workflow._safe_name(rel) or rel.count("/") != 1
      or rel.split("/")[0].casefold() != "output" or not rel.endswith(".py")):
    return None
  return rel


def _text(s, limit=128):
  if not isinstance(s, str) or not s.strip() or not s.isprintable() or len(s) > limit:
    raise ValueError(f"use nonempty printable text up to {limit} characters")
  return s


def _number(x):
  if type(x) not in (float, int) or not abs(x) <= 1e8:
    raise ValueError("use finite millimetres within +/-1e8")
  return float(x)


def _vector(v, lengths=(3,), positive=False):
  if not isinstance(v, list) or len(v) not in lengths:
    raise ValueError(f"expected numeric array of length in {lengths}")
  result = [_number(x) for x in v]
  if positive and min(result) < .001:
    raise ValueError("use positive dimensions of at least .001 mm")
  return result


def _properties(groups):
  if not isinstance(groups, dict) or len(groups) > 12:
    raise ValueError("expected up to 12 property sets")
  out = {}
  for name, fields in groups.items():
    if not isinstance(fields, dict) or not 1 <= len(fields) <= 48:
      raise ValueError("expected a nonempty property map with up to 48 entries")
    out[_text(name)] = props = {}
    for field, value in fields.items():
      if isinstance(value, str):
        _text(value, 240)
      elif type(value) is not bool and (type(value) not in (float, int) or not abs(value) < 1e14):
        raise ValueError("property values must be strings, booleans or finite numbers")
      props[_text(field)] = value
  return out


def _series(item):
  if not isinstance(item, dict):
    raise ValueError("each element must be a record")
  name = _text(item.get("name"), 90)
  kind = _text(item.get("kind"), 80)
  shape = item.get("shape")
  pre = item.get("predefined")
  role = item.get("object_type")
  if not re.fullmatch(r"Ifc[A-Z][A-Za-z0-9]+", kind):
    raise ValueError("kind must be an IFC4 element class")
  if pre is not None and not re.fullmatch("[A-Z][A-Z0-9_]*", _text(pre, 64)):
    raise ValueError("use an uppercase PredefinedType")
  if role is not None:
    _text(role)
  if pre == "USERDEFINED" and role is None:
    raise ValueError("provide object_type for USERDEFINED")
  record = dict(name=name, kind=kind, predefined=pre, object_type=role, shape=shape,
                psets=_properties(item.get("psets", {})))
  if shape == "box":
    angle = _number(item.get("yaw_deg", 0))
    if abs(angle) > 360:
      raise ValueError("yaw_deg must be between -360 and 360")
    record.update(base=_vector(item.get("base")), size=_vector(item.get("size"), positive=True),
                  yaw_deg=angle)
    anchors = ["base"]
  elif shape == "run":
    start, end = (_vector(item.get(k)) for k in ("start", "end"))
    if sum(a != b for a, b in zip(start, end)) != 1 or math.dist(start, end) < .001:
      raise ValueError("a run is a nonzero axis-aligned segment, split at each change of direction")
    record.update(start=start, end=end, section=_vector(item.get("section"), (1, 2), positive=True))
    anchors = ["start", "end"]
  else:
    raise ValueError("use shape box or run")
  if item.keys() - record.keys() - {"repeat"}:
    raise ValueError("unexpected element fields for this shape")
  if "repeat" not in item:
    yield record
    return
  repeat = item["repeat"]
  if (not isinstance(repeat, dict) or set(repeat) != {"count", "step"}
      or type(repeat["count"]) is not int or not 2 <= repeat["count"] <= 512):
    raise ValueError("repeat needs count 2 to 512 and step [dx,dy,dz]")
  step = _vector(repeat["step"])
  if math.hypot(*step) < .001:
    raise ValueError("repeat step is too small")
  for i in range(repeat["count"]):
    copy = dict(record, name=f"{name}-{i+1}")
    for k in anchors:
      copy[k] = [_number(x+i*d) for x, d in zip(record[k], step)]
    yield copy


def expand(model):
  defaults = {"project": "Project", "site": "Site", "building": "Building", "storey": "Level"}
  if not isinstance(model, dict) or model.keys() - defaults.keys() - {"elements"}:
    raise ValueError("provide the spatial names and elements")
  entries = model.get("elements")
  if not isinstance(entries, list) or not 1 <= len(entries) <= 1000:
    raise ValueError("provide 1 to 1000 elements")
  if len(json.dumps(model, allow_nan=False)) > 450000:
    raise ValueError("reduce the record size")
  elements, seen = [], set()
  for i, entry in enumerate(entries):
    try:
      for row in _series(entry):
        name = row["name"].casefold()
        if name in seen or len(elements) >= 1000:
          raise ValueError("expanded names must be unique, up to 1000 elements")
        seen.add(name)
        elements.append(row)
    except ValueError as exc:
      raise ValueError(f"elements[{i}] {exc}") from exc
  return dict(elements=elements, **{k: _text(model.get(k, v)) for k, v in defaults.items()})


def render(model):
  from ifc_solids import build
  parts = expand(model)
  # Emit literals, never interpolate model text into executable statements.
  names = {k: v for k, v in parts.items() if k != "elements"}
  lines = ["import os", "import sys", "", inspect.getsource(build), "",
           "model = " + ascii(names), "model['elements'] = ["]
  size = 0
  for element in parts["elements"]:
    literal = ascii(element)
    size += len(literal)
    if size > 800000:
      raise ValueError("expanded model exceeds script size limit")
    lines.append("    " + literal + ",")
  lines += ["]", "", "if __name__ == '__main__':",
            "    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'model.ifc')",
            "    build(model, path)", ""]
  return "\n".join(lines)
