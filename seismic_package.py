"""Issue the coordinated roof design only after checking inputs and reopening the schedules."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import zipfile

FILES=('design_record.json','diaphragm_plan.dxf','seismic_calculations.xlsx',
       'constraint_register.xlsx','design_basis.md')


def issue(root,target,brief):
  import resource,contextlib
  for k,lim in ((resource.RLIMIT_AS,1536<<20),(resource.RLIMIT_CPU,92)):
    soft,hard=resource.getrlimit(k)
    if soft==resource.RLIM_INFINITY or soft>lim:resource.setrlimit(k,(lim,hard))
  require(os.getcwd()==root and re.fullmatch(r"output/[\w.-]+\.zip",target),'verify delivery folder')
  require(not os.path.lexists(target) and os.path.isdir('output') and not os.path.islink('output'),
          'review existing output before writing')
  folders=('project','templates','library')
  records=evidence(folders)
  opened=Path('task.md').read_bytes()
  require(fingerprint(opened)==records['task.md'] and
          fingerprint(re.sub(rb'\n{3,}',b'\n\n',opened))==brief,'changed brief')
  p=Path(root)
  folder=p/'templates'
  require({q.name for q in folder.iterdir()}==set(FILES),'template list')
  with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
    os.environ['XDG_CACHE_HOME']=tmp
    os.environ['HOME']=tmp
    g=read_geometry(p)
    t=read_tables(p)
    a=site(p,g,t)
    t['project']=a['project']
    z=shortlist(g,t,a)
    formdata=form(folder/FILES[0],g,t,a,z)
    record=json.dumps(formdata,ensure_ascii=False,indent=2,allow_nan=False).encode()
    require(json.loads(record)==formdata,'design record round trip')
    r=z['response']
    path=Path(tmp)/FILES[1]
    draw_plan(folder/FILES[1],path,g,t,formdata,r['views'])
    import ezdxf
    drawing=ezdxf.readfile(str(path))
    require(not drawing.audit().errors and drawing.units==2,'drawing check')
    plan=path.read_bytes()
    rows=sheets(g,t,a,z)
    amounts,_=book_bytes(folder/FILES[2],rows)
    reg=register(p,z['system'])
    requirements,_=book_bytes(folder/FILES[3],{'CONSTRAINT REGISTER':reg})
    md=design_basis(folder/FILES[4],g,t,a,z).encode()
    require(md.count(b'\n## ')==9,'review design basis')
  raw=bundle(dict(zip(FILES,[record,plan,amounts,requirements,md])))
  require(0<len(raw)<4<<20 and evidence(folders)==records,'review archive or changed inputs')
  report=dict(saved=fingerprint(raw),bytes=len(raw),members=list(FILES),cases=len(t['cases']),
        rows={k:len(v) for k,v in rows.items()},requirements=len(reg),checks=len(a['vp']),
        trials=z['trials'],within_assumed_limits=z['passing'],system=z['system'],
        cost_usd=round(z['usd'],2),ticket_usd=round(z['alternate_usd'],2),cap_usd=t['cap_usd'],
        governing_case=max(r['cases'],key=lambda c:r['cases'][c]['shift']),
        displacement_in=r['shift'],early_installation_in=r['early']['shift'],limit_in=a['displacement'],residual=r['residual'],
        max_ratio=max(z['checks'].values()),changed_openings=list(g['changes']))
  summary=json.dumps(report,allow_nan=False)
  publish(target,raw,None)
  print(summary)
