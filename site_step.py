"""Serialize a metric site and polygonal building solids as IFC4 STEP."""
import json
import math
import re
import uuid


_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
_SPECIAL = re.compile(r"['\\]|[^\x20-\x7e]")


def _text(value):
  def escape(match):
    c = match[0]
    if c in ("'", "\\"):
      return c + c
    n = ord(c)
    if 0xD800 <= n <= 0xDFFF:
      raise ValueError("unpaired surrogate in IFC text")
    return f"\\X2\\{n:04X}\\X0\\" if n <= 0xFFFF else f"\\X4\\{n:08X}\\X0\\"
  return "'" + _SPECIAL.sub(escape, value) + "'"


def _real(value):
  n = float(value)
  if not math.isfinite(n):
    raise ValueError("expected a finite IFC measure")
  if n == 0:
    return "0."
  mantissa, sep, exponent = repr(n).upper().partition("E")
  if "." not in mantissa:
    mantissa += "."
  return mantissa + sep + exponent


def _scalar(value):
  if isinstance(value, str):
    return "IFCTEXT(" + _text(value) + ")"
  if type(value) is bool:
    return "IFCBOOLEAN(.T.)" if value else "IFCBOOLEAN(.F.)"
  if type(value) is int:
    return f"IFCINTEGER({value})"
  if type(value) is float:
    return "IFCREAL(" + _real(value) + ")"
  raise ValueError("expected a scalar IFC property")


def render(model):
  """Return a complete ASCII STEP physical file. All coordinates are in metres."""
  lines = [
      "ISO-10303-21;", "HEADER;", "FILE_DESCRIPTION(('IFC4'),'2;1');",
      "FILE_NAME('model.ifc','1970-01-01T00:00:00',(''),(''),'','','');",
      "FILE_SCHEMA(('IFC4'));", "ENDSEC;", "DATA;",
  ]
  header = len(lines)
  namespace = uuid.uuid5(uuid.NAMESPACE_OID, json.dumps([model["project"], model["site"]]))

  def guid(*keys):
    n = uuid.uuid5(namespace, json.dumps(keys)).int
    return "'" + "".join(_DIGITS[(n >> shift) & 63] for shift in range(126, -1, -6)) + "'"

  def add(kind, *fields):
    ref = f"#{len(lines) - header + 1}"
    lines.append(ref + "=" + kind + "(" + ",".join(fields) + ");")
    return ref

  def group(items):
    return "(" + ",".join(items) + ")"

  def point(*coords):
    return add("IFCCARTESIANPOINT", group(map(_real, coords)))

  def axes(z):
    return add("IFCAXIS2PLACEMENT3D", point(0, 0, z), "$", "$")

  def aggregate(key, parent, children):
    if children:
      add("IFCRELAGGREGATES", guid("children", key), "$", "$", "$", parent, group(children))

  def properties(key, owner, groups):
    for name, values in sorted(groups.items()):
      refs = [add("IFCPROPERTYSINGLEVALUE", _text(k), "$", _scalar(v), "$")
              for k, v in sorted(values.items())]
      pset = add("IFCPROPERTYSET", guid("pset", key, name), "$", _text(name), "$", group(refs))
      add("IFCRELDEFINESBYPROPERTIES", guid("defines", key, name), "$", "$", "$",
          group([owner]), pset)

  metre = add("IFCSIUNIT", "*", ".LENGTHUNIT.", "$", ".METRE.")
  radian = add("IFCSIUNIT", "*", ".PLANEANGLEUNIT.", "$", ".RADIAN.")
  units = add("IFCUNITASSIGNMENT", group([metre, radian]))
  origin = axes(0)
  up = add("IFCDIRECTION", "(0.,0.,1.)")
  context = add("IFCGEOMETRICREPRESENTATIONCONTEXT", "$", "'Model'", "3", "1.E-7", origin, "$")
  body = add("IFCGEOMETRICREPRESENTATIONSUBCONTEXT", "'Body'", "'Model'", "*", "*", "*", "*",
             context, "$", ".MODEL_VIEW.", "$")
  project = add("IFCPROJECT", guid("project"), "$", _text(model["project"]), "$", "$", "$", "$",
                group([context]), units)
  placement = add("IFCLOCALPLACEMENT", "$", origin)
  site = add("IFCSITE", guid("site"), "$", _text(model["site"]), "$", "$", placement, "$",
             "$", ".ELEMENT.", "$", "$", "$", "$", "$")
  aggregate("project", project, [site])
  properties("site", site, model["site_psets"])

  buildings, counts = [], {}
  for item in model["buildings"]:
    name = item["name"]
    counts[name] = counts.get(name, 0) + 1
    key = ("building", name, counts[name])
    # Building frames coincide with the site frame. The solid alone is offset
    # by the base, so the storey coordinates are already world elevations.
    frame = add("IFCLOCALPLACEMENT", placement, origin)
    vertices = [point(x, y) for x, y in item["footprint"]]
    outline = add("IFCPOLYLINE", group(vertices + vertices[:1]))
    profile = add("IFCARBITRARYCLOSEDPROFILEDEF", ".AREA.", "$", outline)
    solid = add("IFCEXTRUDEDAREASOLID", profile, axes(item["base"]), up, _real(item["height"]))
    shape = add("IFCSHAPEREPRESENTATION", body, "'Body'", "'SweptSolid'", group([solid]))
    rep = add("IFCPRODUCTDEFINITIONSHAPE", "$", "$", group([shape]))
    building = add("IFCBUILDING", guid(key), "$", _text(name), "$", "$", frame, rep,
                   "$", ".ELEMENT.", "$", "$", "$")
    buildings.append(building)
    properties(key, building, item["psets"])
    levels = []
    for i, z in enumerate(item["storeys"], 1):
      local = add("IFCLOCALPLACEMENT", frame, axes(z))
      levels.append(add("IFCBUILDINGSTOREY", guid("level", key, _real(z)), "$",
                        _text(f"Level {i}"), "$", "$", local, "$", "$", ".ELEMENT.", _real(z)))
    aggregate(key, building, levels)
  aggregate("site", site, buildings)
  return "\n".join([*lines, "ENDSEC;", "END-ISO-10303-21;", ""])
