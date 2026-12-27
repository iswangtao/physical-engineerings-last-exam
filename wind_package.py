"""Build and inspect a single wind package from issued design and survey records."""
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

FILES=('lateral_schedule.xlsx','diaphragm_plan.dxf','constraint_register.xlsx',
       'calculations.pdf','design_basis.md')


def evidence(folders=('project','templates')):
  fd=os.open('.',os.O_RDONLY|os.O_DIRECTORY)
  try:
    records={'task.md':fingerprint(read(fd,'task.md',128<<10))}
  finally:
    os.close(fd)
  total=0
  for name in folders:
    require(os.path.isdir(name) and not os.path.islink(name),'check issued directory')
    for path,dirs,files,fd in os.fwalk(name,follow_symlinks=False):
      require(path.count('/')<6 and len(files)+len(dirs)<256,'review issued record set')
      for d in dirs:
        require(stat.S_ISDIR(os.stat(d,dir_fd=fd,follow_symlinks=False).st_mode),'linked folder')
      for leaf in files:
        raw=read(fd,leaf,8<<20)
        total+=len(raw)
        require(total<=48<<20 and len(records)<400,'record set limit')
        if leaf.lower().endswith(('.xlsx','.docx')):
          with office(raw) as doc:
            require(not any('externalLinks/' in m for m in doc.namelist()),'linked records')
        records[os.path.join(path,leaf)]=fingerprint(raw)
  return records


def issue(root,target,brief):
  import resource
  for k,lim in ((resource.RLIMIT_AS,1536<<20),(resource.RLIMIT_CPU,74)):
    soft,hard=resource.getrlimit(k)
    if soft==resource.RLIM_INFINITY or soft>lim:resource.setrlimit(k,(lim,hard))
  require(os.getcwd()==root and re.fullmatch(r"output/[\w.-]+\.zip",target),'verify delivery folder')
  require(not os.path.lexists(target) and os.path.isdir('output') and not os.path.islink('output'),
          'review existing output before writing')
  records=evidence()
  opened=Path('task.md').read_bytes()
  require(fingerprint(opened)==records['task.md'] and
          fingerprint(re.sub(rb'\n{3,}',b'\n\n',opened))==brief,'changed brief')
  p=Path(root)
  folder=p/'templates'
  data=read_model(p)
  props=read_tables(p,data)
  test=verify_strip(props)
  z=design_roof(data,props)
  detail={}
  assemble(data,props,props['report'],z['decks'],z['bars'],alternate=True,detail=detail)
  rows=schedules(data,props,z)
  reg=register(p,data)
  amounts,report=book_bytes(folder/'lateral_schedule_template.xlsx',rows)
  requirements,_=book_bytes(folder/'constraint_register_template.xlsx',{'Register':reg})
  with tempfile.TemporaryDirectory() as tmp:
    import contextlib
    os.environ['XDG_CACHE_HOME']=tmp
    os.environ['HOME']=tmp
    path=Path(tmp)/FILES[1]
    walls={k:dict(w,ends=sorted(w['ends'])) for k,w in data['wall_lines'].items()}
    for k,w in walls.items():
      require(w['ends'][0]==data['station_start_ft'][k],'check station direction')
    with contextlib.redirect_stdout(io.StringIO()):
      draw_plan(folder/'diaphragm_plan_template.dxf',path,dict(data,wall_lines=walls),report)
    import ezdxf
    drawing=ezdxf.readfile(str(path))
    require(not drawing.audit().errors and drawing.units==2,'drawing check')
    plan=path.read_bytes()
  pdf=calculations(data,props,z,test,detail)
  import pymupdf as fitz
  with fitz.open(stream=pdf,filetype='pdf') as doc:
    require(len(doc)>0 and all(page.rect.width==612 and page.rect.height==792
        and 'ASD' in page.get_text() for page in doc),'check sheet sizes or load basis')
    pages=len(doc)
  md=design_basis(data,props,z).encode()
  parts=dict(zip(FILES,[amounts,plan,requirements,pdf,md]))
  raw=bundle(parts)
  require(0<len(raw)<4<<20 and evidence()==records,'review archive or changed inputs')
  publish(target,raw,None)
  print(json.dumps(dict(saved=fingerprint(raw),bytes=len(raw),members=list(parts),
    rows={k:len(v) for k,v in rows.items()},requirements=len(reg),sheets=pages,
    trials=z['trials'],cost_usd=round(z['usd'],2),ratios=z['checks'],
    delta=z['delta'],deflection_in=float(z['results']['drift'].max()),limit_in=props['deflection'],
    field_cuts=props['added'],changed_tops=props['changed'],station_rule='first in ascending grid order on ties'),
    allow_nan=False))
