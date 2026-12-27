"""Initial seismic issue for an explicit roof and panel submittal."""
import base64
import gzip
import hashlib
import inspect
import json
import re

import seismic_basis
import seismic_catalog
import seismic_design
import seismic_drawing
import seismic_geometry
import seismic_model
import seismic_package
import seismic_register
import seismic_schedules
import section_bridge
import section_package
import wind_mesh
import wind_package
import wind_schedules


def select(root,paths,brief):
  text=brief.casefold()
  if not all(k in text for k in ('seismic','precast','diaphragm','pierced','shear wall','deck attachment',
        'no enclosing folder','templates/','parapet_anchorage','wall_forces','chord_forces',
        'diaphragm_shear','deck_zone','seismic force-resisting')):
    return
  expected=re.findall(r"(?m)^\| \x60([^\x60\n]+)\x60 \|",brief)
  if sorted(expected)!=sorted(seismic_package.FILES):return
  state=section_bridge.contract(root,paths,brief)
  if state and section_bridge.first_issue(brief,state):
    state['brief']=hashlib.sha256(re.sub(r'\n{3,}','\n\n',brief).encode()).hexdigest()
    return state


def command(state):
  code=''
  for module in (seismic_geometry,seismic_catalog,seismic_model,seismic_design,seismic_drawing,
                 seismic_register,seismic_schedules,seismic_basis,seismic_package):
    code+=inspect.getsource(module)+'\n\n'
  for module,names in [(wind_mesh,('slope','stiffness','diaphragm','torque')),
                       (wind_package,('evidence',)),(wind_schedules,('book_bytes',)),
                       (section_package,('require','read','fingerprint','office','bundle','publish'))]:
    for name in names:code+=inspect.getsource(getattr(module,name))+'\n'
  args=tuple(state[k] for k in ('root','target','brief'))
  code+=("\ntry:\n  issue(*"+repr(args)+")\nexcept Exception as exc:\n"
         "  raise SystemExit(type(exc).__name__+' '+str(exc)[:240])\n")
  # Transport the checked-in sources in one argument below the shell's size limit.
  packed=base64.b64encode(gzip.compress(code.encode(),mtime=0)).decode('ascii')
  if len(packed)>119000:raise ValueError('check analysis program size')
  return ("set -o pipefail\nprintf '%s' '"+packed+"' | base64 -d | gzip -dc | "
          "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python3 -IB -\n")


def receipt(result):
  if not result.startswith('exit code 0\n') or len(result)>5500:
    raise ValueError('inspect deliverables '+result[-240:])
  info=json.loads(result.partition('\n')[2])
  if (not re.fullmatch('[a-f0-9]{64}',info['saved']) or info['members']!=list(seismic_package.FILES)
      or len(info['rows'])!=6 or not all(info['rows'].values()) or info['requirements']<=0
      or info['rows']['WALL_FORCES']!=info['cases'] or not info['checks']):
    raise ValueError('check seismic receipt')
  return info
