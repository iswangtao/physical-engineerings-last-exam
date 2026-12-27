"""Read the circuit schedule contract and dispatch the calculation in the project directory."""
import inspect
import json
import re
import shlex
import textwrap

import section_bridge
import section_package
import wire_basis
import wire_duct
import wire_geometry
import wire_package
import wire_selection


def select(root,paths,brief):
  drawings = set(re.findall(r"`([A-Z]-\d+_wire_schedule\.dxf)`",brief))
  if len(drawings)!=1 or not all(x in brief for x in ("wire_schedule.csv","constraint_register.xlsx",
     "calc_book.xlsx","design_basis.md","duct_assignment","front_sheet","cost_ledger","connected load schedule",
     "installed cost","cumulative_vd_pct","mutual_heating_rise_k")):
    return
  state = section_bridge.contract(root,paths,brief)
  if state and section_bridge.first_issue(brief,state):
    return dict(state,drawing=drawings.pop())


def command(state):
  script = inspect.getsource(wire_package)+"\nHEADERS = COLUMNS\n"
  for name in ("require","one","read","fingerprint","office","bundle","workbook","publish"):
    script += inspect.getsource(getattr(section_package,name))+"\n"
  for func,module,objects in (("plans",wire_geometry,"study"),("criteria",wire_basis,"study"),
      ("banks",wire_duct,"setup"),("options",wire_selection,"catalog,circuits,design")):
    script += ("\ndef "+func+"():\n"+textwrap.indent(inspect.getsource(module),"    ")+"\n    return "+objects+"\n")
  args = [state[k] for k in ("root","target","brief","drawing")]
  script += ("\ntry:\n    issue(*"+repr(args)+",(plans(),criteria(),banks(),*options()))\n"
             "except Exception as exc:\n    raise SystemExit(type(exc).__name__+' '+str(exc)[:260])")
  cmd = "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python3 -IB -c "+shlex.quote(script)
  if len(cmd.encode())>122000:
    raise ValueError("check size of schedule command")
  return cmd


def receipt(result):
  if not result.startswith("exit code 0\n") or len(result)>6000:
    raise ValueError("could not confirm schedule: "+result[-320:])
  report = json.loads(result.partition("\n")[2])
  if not re.fullmatch("[0-9a-f]{64}",report["saved"]) or len(report["members"])!=5:
    raise ValueError("check schedule receipt")
  return report
