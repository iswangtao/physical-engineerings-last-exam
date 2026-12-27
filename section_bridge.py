"""Run the checked section compiler within the task's own filesystem."""
import hashlib
import inspect
import json
import posixpath
import re
import shlex
import textwrap

import feeder_study
import guide_text
import lighting_study
import section_package
import step_load
import workflow


def contract(root,paths,brief):
  if not (len(paths)==1 and workflow._project_dir(root) and workflow._safe_name(root[1:])):
    return
  target = posixpath.relpath(paths[0],root) if paths[0].startswith("/") else paths[0]
  if not re.fullmatch(r"output/[\w.-]+\.zip",target) or not workflow._safe_name(target):
    return
  return dict(root=root,target=target,source=None,last=None,brief=hashlib.sha256(brief.encode()).hexdigest())


def select(root,paths,brief):
  if not all(term in brief.casefold() for term in ("guide specification","specs/",".docx",
            "design_basis.xlsx","task order","stepload",
            "photometric","shortcircuit","feeders","applies_to","section format")):
    return
  return contract(root,paths,brief)


def first_issue(brief,project):
  """Require matching delivery and early revision instructions in the opening."""
  paragraphs = re.split(r"\n[ \t]*\n",brief.strip(),maxsplit=2)
  if len(paragraphs)<2:
    return False
  absolute = posixpath.join(project["root"],project["target"])
  if not paragraphs[0].endswith("; write your deliverable to `"+absolute+"`."):
    return False
  request = (r"(?i:Write a first complete version of) `"+re.escape(project["target"])+
             r"` within your first ~?[1-9][0-9]* steps, then iterate on it in place(?=[:.])")
  return bool(re.match(request,paragraphs[1]) and
              len(re.findall(r"(?im)^write a first complete version of ",brief))==1)


def command(state,edits=None):
  if edits is None:
    edits = []
  if (not isinstance(edits,list) or len(edits)>18 or
      any(not isinstance(e,dict) or set(e)!={"section","part","text"}
          or any(not isinstance(v,str) for v in e.values()) for e in edits)):
    raise ValueError("expected section, part and text for each addition")
  rows = [(e["section"],e["part"],e["text"]) for e in edits]
  args = (state["brief"],state["root"],state["target"],state["source"],state["last"],rows)
  # Keep each trusted module in its own scope. Project files are read as data.
  script = inspect.getsource(section_package)+"\n"
  for key,module,func in (("generating",step_load,"study"),("distribution",feeder_study,"study"),
                          ("lighting",lighting_study,"study"),("guide",guide_text,"render")):
    script += ("\ndef "+key+"():\n"+textwrap.indent(inspect.getsource(module),"    ")+
               "\n    return "+func+"\n")
  script += ("\ntry:\n  issue([generating(),distribution(),lighting()],guide(),*"+repr(args)+")"
             "\nexcept Exception as exc:\n  raise SystemExit(type(exc).__name__+' '+str(exc)[:340])")
  cmd = "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python3 -IB -c "+shlex.quote(script)
  if len(cmd.encode())>124000:
    raise ValueError("reduce project additions")
  return cmd


def report(result,state):
  if len(result)>30000 or not result.startswith("exit code 0\n"):
    raise ValueError("review specifications and source records. "+result[-420:])
  report = json.loads(result.partition("\n")[2])
  digest = report["source"]
  if (not re.fullmatch("[a-f0-9]{64}",digest) or
      set(report["rows"])!=set(section_package.HEADERS) or
      report["rows"]["Sections"]!=len(report["sections"])):
    raise ValueError("check design scope")
  if state["source"]:
    if state["source"]!=digest or not re.fullmatch("[a-f0-9]{64}",report["saved"]):
      raise ValueError("check project revision")
    state["last"] = report["saved"]
  state["source"] = digest
  return report
