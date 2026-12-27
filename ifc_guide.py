"""Small IfcOpenShell examples for millimetre IFC4 briefs."""
import re

SETUP = '''import ifcopenshell as ifc
import ifcopenshell.validate as iv
from ifcopenshell.api import aggregate, context, geometry, root, spatial, unit
import numpy as np
f = ifc.file(schema="IFC4")
def new(kind, name):
    return root.create_entity(f, ifc_class=kind, name=name)
project = new("IfcProject", "Project")
length = unit.add_si_unit(f, unit_type="LENGTHUNIT", prefix="MILLI")
unit.assign_unit(f, units=[length])
level = project
for kind in ("IfcSite", "IfcBuilding", "IfcBuildingStorey"):
    child = new(kind, kind)
    aggregate.assign_object(f, products=[child], relating_object=level)
    level = child
model = context.add_context(f, context_type="Model")
body = context.add_context(f, context_type="Model", context_identifier="Body",
                           target_view="MODEL_VIEW", parent=model)
def locate(obj, xyz_mm):
    spatial.assign_container(f, products=[obj], relating_structure=level)
    matrix = np.eye(4)
    matrix[:3, 3] = np.asarray(xyz_mm, dtype=float) / 1000.
    geometry.edit_object_placement(f, product=obj, matrix=matrix, is_si=True)'''

CHECK = '''f.write(path)
log = iv.json_logger()
iv.validate(ifc.open(path), log, express_rules=True)
print(len(log.statements), log.statements[:2])'''


def reference(brief):
  text = " ".join(brief.lower().split())
  if not (re.search(r"\bifcopenshell\s*==\s*0\.8\.4\b(?!\.\d|[-+]\w)", text)
          and re.search(r"\bifc4\b", text)
          and re.search(r"\bmillimet(?:re|er) project units\b", text)):
    return ""
  return (
      "\n\nProbe the installed API on one named product before building the whole model. "
      "Example for a new file. Adapt the hierarchy and add real geometry, rotations, names, "
      "property sets and stable identifiers from the brief.\n\n" + SETUP +
      "\n\nPass class names as strings. For raw entities use f.create_entity("
      "'IfcCartesianPoint', Coordinates=(0., 0.)) with project units. "
      "locate handles translation only. Set path to a scratch IFC filename and check the "
      "reopened file. Use the required destination in the final script.\n\n" + CHECK
  )


def repair(output):
  """Identify API mismatches from a Python exception. No changes to the model."""
  lines = output[-4096:].strip().splitlines()
  if not lines:
    return ""
  error = lines[-1]
  if (error.startswith("ModuleNotFoundError: No module named 'ifcopenshell.schema'")
      or error.startswith("ImportError: cannot import name 'schema' from 'ifcopenshell'")
      or error.startswith("AttributeError: module 'ifcopenshell' has no attribute 'schema'")):
    note = ('Remove the schema import. For construction use f = ifcopenshell.file(schema="IFC4"). '
            'For validation pass express_rules=True to ifcopenshell.validate.validate.')
  elif error.startswith("AttributeError: module 'ifcopenshell' has no attribute 'new'"):
    note = 'Use f = ifcopenshell.file(schema="IFC4").'
  elif (error.startswith("AttributeError: 'file' object has no attribute 'add_entity'")
        and any(".add_entity(" in s for s in lines[:-1])):
    note = ('Use f.create_entity(class_name, **attributes) with a string class name. '
            'Use root.create_entity(f, ifc_class=class_name, name=name) for a named IfcRoot.')
  elif (error.startswith("TypeError: string indices must be integers")
        and any(re.search(r"""\b(?:create_entity|add_entity)\(\s*[\w.]+\[['"]Ifc\w+['"]\]""",
                          s) for s in lines[:-1])):
    note = ('Pass the IFC class name directly as a string. The file schema name is also a string. '
            'Check every entity constructor for the same indexing error.')
  else:
    return ""
  return "\nIFC API check. " + note + " Apply the fix in the saved script and rerun it."
