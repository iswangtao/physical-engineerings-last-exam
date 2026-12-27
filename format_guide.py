"""Probe optional task-side libraries for deliverables specified by a package checklist."""
import re
import shlex


# The project supplies filenames and data. Only these fixed imports run during the probe.
FORMATS = {
    ".xlsx": (
        "openpyxl",
        "from openpyxl import Workbook, load_workbook",
        "Use load_workbook(template) and check wb.sheetnames. Fill named sheets and save "
        "a copy with wb.save(dest). Reopen with load_workbook(dest) and verify headers, "
        "values, units and formulas. An empty search result can mean an unfilled template.",
    ),
    ".dxf": (
        "ezdxf",
        "import ezdxf",
        "Use doc = ezdxf.readfile(template). Inspect units and layers. Add calculated "
        "geometry to doc.modelspace(), then doc.saveas(dest). Reopen and audit the copy.",
    ),
    ".pdf": (
        "reportlab",
        "from reportlab.pdfgen.canvas import Canvas",
        "For a new PDF use pdf = Canvas(dest), pdf.drawString(x, y, text), pdf.showPage() "
        "and pdf.save(). Check pagination and extract the text to verify the calculations.",
    ),
}


def requested(members):
  return [ext for ext in FORMATS if any(path.lower().endswith(ext) for path in members)]


def extensions(plan):
  """An uncertain number of members need not imply an uncertain file format."""
  names = list(plan.get("required", ()))
  for hint in plan.get("advisory", ()):
    match = re.fullmatch(r"Expand ([\w.-]+) for \w+ in \{[\w ,.-]{1,150}\}", hint)
    if match:
      names.append(match[1])
  return requested(names)


def command(extensions):
  if not extensions:
    return ""
  code = ["import contextlib"]
  for ext in extensions:
    name, statement, _ = FORMATS[ext]
    code.append("try:\n    with contextlib.redirect_stdout(None), contextlib.redirect_stderr(None):"
                f"\n        {statement}\nexcept Exception:\n    pass\nelse:\n    print({name!r})")
  return ("OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python3 -IB -c "
          + shlex.quote("\n".join(code)))


def advice(extensions, output):
  status, _, text = output.partition("\n")
  if status != "exit code 0":
    return ""
  lines = text.splitlines()
  known = [FORMATS[e] for e in extensions]
  if len(lines) > len(known) or len(set(lines)) != len(lines) or not set(lines) <= {k for k, _, _ in known}:
    return ""
  examples = [f"`{statement}`\n{guide}" for name, statement, guide in known if name in lines]
  if not examples:
    return ""
  return ("\n\nImports verified in the task environment. Write a Python script and run it "
          "with bash using python3 -IB. Preserve any templates. Create real content from "
          "project evidence and calculations, then inspect the saved files.\n"
          + "\n".join(examples))
