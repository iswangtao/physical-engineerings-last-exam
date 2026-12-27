"""Dispatch semi-rigid roof analysis for a matching schedule and drawing contract."""
import hashlib
import inspect
import json
import re

import section_bridge
import section_package
import wind_basis
import wind_drawing
import wind_materials
import wind_mesh
import wind_model
import wind_package
import wind_register
import wind_report
import wind_schedules


def select(root,paths,brief):
  text=brief.casefold()
  if not all(k in text for k in ('wind', 'roof', 'diaphragm', 'shear wall', 'precast',
           'wind study','deckzones','chordschedule','station_frac','key_reaction_kips',
           'mesh_size_ft','k_kip_per_in','exactly these five files',*wind_package.FILES)):
    return
  expected=re.findall(r"(?m)^\*\*[1-9]\. \x60([^\x60\n]+)\x60\*\*",brief)
  if sorted(expected)!=sorted(wind_package.FILES):
    return
  state=section_bridge.contract(root,paths,brief)
  if state:
    # Some project notes repeat the same deadline with a shorter wording.
    note=(r"(?im)^write a first complete version of \x60"+re.escape(state['target'])+
          r"\x60 early and improve it in place(?=:)")
    opening=re.sub(note,'',brief,count=1)
    if section_bridge.first_issue(opening,state):
      state['brief']=hashlib.sha256(re.sub(r'\n{3,}','\n\n',brief).encode()).hexdigest()
      return state


def command(state):
  code=''
  for module in (wind_model,wind_materials,wind_mesh,wind_register,wind_schedules,
                 wind_drawing,wind_basis,wind_report,wind_package):
    code+=inspect.getsource(module)+'\n\n'
  for name in ('require','read','fingerprint','office','bundle','publish'):
    code+=inspect.getsource(getattr(section_package,name))+'\n'
  args=tuple(state[k] for k in ('root','target','brief'))
  code+=("\ntry:\n  issue(*"+repr(args)+")\nexcept Exception as exc:\n"
         "  raise SystemExit(type(exc).__name__+' '+str(exc)[:240])\n")
  end='END_ROOF_ANALYSIS'
  if end in code.splitlines() or len(code.encode())>120000:raise ValueError('check analysis program')
  return ("OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python3 -IB - <<'"+
          end+"'\n"+code+end+"\n")


def receipt(result):
  if not result.startswith('exit code 0\n') or len(result)>5500:
    raise ValueError('inspect deliverables '+result[-240:])
  info=json.loads(result.partition('\n')[2])
  if (not re.fullmatch('[a-f0-9]{64}',info['saved']) or info['members']!=list(wind_package.FILES)
      or len(info['rows'])!=9 or not all(info['rows'].values()) or not 0<info['requirements']<=150):
    raise ValueError('check wind receipt')
  return info
