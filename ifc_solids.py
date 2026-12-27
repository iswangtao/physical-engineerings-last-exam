"""Millimetre IFC4 swept solids for an ordered list of building elements."""


def build(model, path):
  """Write an IFC4 project. Element axes are expressed in storey coordinates."""
  import json
  import math
  import uuid
  import ifcopenshell as ifc

  f = ifc.file(schema="IFC4")
  f.header.file_name.name = "model.ifc"
  f.header.file_name.time_stamp = "1970-01-01T00:00:00"
  entity = f.create_entity
  schema = ifc.ifcopenshell_wrapper.schema_by_name("IFC4")
  namespace = uuid.uuid5(uuid.NAMESPACE_OID, json.dumps(
      [model[k] for k in ("project", "site", "building", "storey")]))

  def guid(*parts):
    return ifc.guid.compress(uuid.uuid5(namespace, json.dumps(parts)).hex)

  up = (0., 0., 1.)
  east = (1., 0., 0.)

  def direction(vector):
    return entity("IfcDirection", DirectionRatios=tuple(map(float, vector)))

  def axes(origin=(0., 0., 0.), z=up, x=east):
    return entity("IfcAxis2Placement3D",
                  Location=entity("IfcCartesianPoint", Coordinates=tuple(map(float, origin))),
                  Axis=direction(z), RefDirection=direction(x))

  def placement(parent, frame):
    return entity("IfcLocalPlacement", PlacementRelTo=parent, RelativePlacement=frame)

  unit = entity("IfcSIUnit", UnitType="LENGTHUNIT", Prefix="MILLI", Name="METRE")
  units = entity("IfcUnitAssignment", Units=[unit])
  context = entity("IfcGeometricRepresentationContext", ContextType="Model",
                   CoordinateSpaceDimension=3, Precision=1e-6, WorldCoordinateSystem=axes())
  body = entity("IfcGeometricRepresentationSubContext", ContextIdentifier="Body",
                ContextType="Model", ParentContext=context, TargetView="MODEL_VIEW")
  parent = entity("IfcProject", GlobalId=guid("project"), Name=model["project"],
                  RepresentationContexts=[context], UnitsInContext=units)
  parent_frame = None
  for label, kind in (("site", "IfcSite"), ("building", "IfcBuilding"),
                      ("storey", "IfcBuildingStorey")):
    parent_frame = placement(parent_frame, axes())
    child = entity(kind, GlobalId=guid(label), Name=model[label],
                   CompositionType="ELEMENT", ObjectPlacement=parent_frame)
    entity("IfcRelAggregates", GlobalId=guid("aggregate", label),
           RelatingObject=parent, RelatedObjects=[child])
    parent = child
  parent.Elevation = 0.

  def geometry(item):
    if item["shape"] == "box":
      w, h, depth = map(float, item["size"])
      angle = math.radians(float(item["yaw_deg"]) % 360.)
      frame = axes(item["base"], up, (math.cos(angle), math.sin(angle), 0.))
      section = (w, h)
    elif item["shape"] == "run":
      start = tuple(map(float, item["start"]))
      delta = [float(b) - a for a, b in zip(start, item["end"])]
      if len(delta) != 3 or sum(d != 0 for d in delta) != 1:
        raise ValueError("run must have one nonzero axial displacement")
      depth = max(map(abs, delta))
      z = tuple(d / depth for d in delta)
      # Local Z follows the run. Local Y is up on horizontal runs.
      x = east if z[2] else (-z[1], z[0], 0.)
      frame = axes(start, z, x)
      section = tuple(map(float, item["section"]))
    else:
      raise ValueError("unknown primitive")
    if not all(math.isfinite(d) and d > 0 for d in (*section, depth)):
      raise ValueError("expected positive finite dimensions")
    if len(section) == 1:
      profile = entity("IfcCircleProfileDef", ProfileType="AREA", Radius=section[0] / 2.)
    elif len(section) == 2:
      profile = entity("IfcRectangleProfileDef", ProfileType="AREA",
                       XDim=section[0], YDim=section[1])
    else:
      raise ValueError("expected a diameter or a width and height")
    solid = entity("IfcExtrudedAreaSolid", SweptArea=profile, Position=axes(),
                   ExtrudedDirection=direction(up), Depth=depth)
    rep = entity("IfcShapeRepresentation", ContextOfItems=body, RepresentationIdentifier="Body",
                 RepresentationType="SweptSolid", Items=[solid])
    return placement(parent_frame, frame), entity("IfcProductDefinitionShape", Representations=[rep])

  def properties(product, psets):
    types = {str: "IfcText", int: "IfcInteger", float: "IfcReal", bool: "IfcBoolean"}
    for name, values in sorted(psets.items()):
      props = []
      for key, value in sorted(values.items()):
        if type(value) not in types or (type(value) is float and not math.isfinite(value)):
          raise ValueError("expected a finite scalar property")
        nominal = entity(types[type(value)], value)
        props.append(entity("IfcPropertySingleValue", Name=key, NominalValue=nominal))
      if not props:
        raise ValueError("empty property set")
      group = entity("IfcPropertySet", GlobalId=guid("properties", product.GlobalId, name),
                     Name=name, HasProperties=props)
      entity("IfcRelDefinesByProperties", GlobalId=guid("defines", product.GlobalId, name),
             RelatedObjects=[product], RelatingPropertyDefinition=group)

  products, occurrences = [], {}
  for item in model["elements"]:
    kind, name = item["kind"], item["name"]
    declaration = schema.declaration_by_name(kind)
    if declaration.name() != kind or declaration.is_abstract():
      raise ValueError(f"expected a concrete IFC4 class: {kind}")
    key = (kind, name)
    index = occurrences.get(key, 0)
    occurrences[key] = index + 1
    product = entity(kind, GlobalId=guid("element", kind, name, index), Name=name)
    if not product.is_a("IfcElement"):
      raise ValueError(f"expected an IfcElement: {kind}")
    product.ObjectType = item["object_type"]
    flag = item["predefined"]
    if flag is not None:
      # Assign the enumeration directly. An unknown literal must not silently
      # become USERDEFINED or overwrite the caller's separate ObjectType.
      try:
        product.PredefinedType = flag
      except (AttributeError, RuntimeError, TypeError, ValueError):
        raise ValueError(f"invalid PredefinedType for {kind}: {flag}") from None
      if product.PredefinedType != flag or (flag == "USERDEFINED" and not product.ObjectType):
        raise ValueError(f"invalid PredefinedType or missing ObjectType for {kind}: {flag}")
    product.ObjectPlacement, product.Representation = geometry(item)
    properties(product, item["psets"])
    products.append(product)
  if products:
    entity("IfcRelContainedInSpatialStructure", GlobalId=guid("contains"),
           RelatedElements=products, RelatingStructure=parent)
  f.write(str(path))
