"""Native DOCX for new reports. No template editing, signatures or service writes."""
import base64
from hashlib import sha256
import inspect
from io import BytesIO
import posixpath
import re
import shlex
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
import zipfile


def enabled(brief, paths, handoff):
  if re.search(r"(?i)\b(?:template\w*|letterhead|(?:attached|supplied|house|provided|standard)"
               r"\s+(?:\w+\s+){0,3}forms?|(?:keep|preserve)\s+(?:the\s+)?(?:existing|original)"
               r"\s+(?:format|layout|sections)|(?:revise|edit|update|modify)\s+(?:the\s+)?"
               r"(?:attached|existing|original)\s+(?:memo|document|report))\b", brief):
    return False
  return (any(p.lower().endswith(".docx") for p in paths)
          or handoff["word"] and any(p.endswith("/") for p in paths)
          or not paths and any(n.lower().endswith(".docx") for n in handoff["names"]))


def destination(path, workdir, outputs, names):
  """Allow an explicit target or a named local draft under the project."""
  if (not isinstance(path, str) or len(path)>768 or not path.lower().endswith(".docx")
      or not path.startswith("/") or path.startswith("//") or ".." in path.split("/")
      or not re.fullmatch(r"[\w ./()+,'&-]+", path)):
    raise ValueError("choose a local project .docx path")
  path = posixpath.normpath(path)
  if any(part.startswith(".") or not part.strip() or part.endswith((" ", "."))
         for part in path[1:].split("/")):
    raise ValueError("use a visible document name")
  base, leaf = posixpath.split(path)
  roots = ["/filesystem", "/workspace", "/app/files"]
  if workdir not in ("/", "/app", "") and posixpath.isabs(workdir):
    roots.append(posixpath.normpath(workdir))
  allowed = any(path.startswith(r + "/") for r in roots)
  exact = [posixpath.normpath(p) for p in outputs if p.lower().endswith(".docx")]
  dirs = [posixpath.normpath(p) for p in outputs if p.endswith("/")]
  if not allowed or not (path in exact or base in dirs or not outputs and leaf in names):
    raise ValueError("use the requested Word name and location, or the requested output directory")
  return path


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006"
WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml"
WIDTH = 9360


def styles():
  parts = []
  for key, name, size, before in (("Normal", "Normal", 24, 0), ("Title", "Title", 36, 0),
                                   ("Heading1", "heading 1", 30, 240), ("Cell", "Cell", 22, 0)):
    default = ' w:default="1"' if key == "Normal" else ""
    heading = key in ("Heading1", "Title")
    keep = "<w:keepNext/><w:keepLines/>" if heading else ""
    bold = "<w:b/>" if heading else ""
    outline = '<w:outlineLvl w:val="0"/>' if key == "Heading1" else ""
    parts.append(f'<w:style w:type="paragraph" w:styleId="{key}"{default}><w:name w:val="{name}"/>'
                 f'<w:next w:val="Normal"/><w:pPr>{keep}<w:widowControl/>'
                 f'<w:spacing w:before="{before}" w:after="{20 if key=="Cell" else 120}" '
                 f'w:line="264" w:lineRule="auto"/>{outline}</w:pPr><w:rPr>'
                 f'<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/>'
                 f'{bold}<w:color w:val="000000"/><w:sz w:val="{size}"/></w:rPr></w:style>')
  return f'<w:styles xmlns:w="{W}">' + "".join(parts) + "</w:styles>"


def paragraph(text, style="Normal", heading=False, right=False):
  align = '<w:jc w:val="right"/>' if right else ""
  keep = "<w:keepNext/>" if heading else ""
  emphasis = "<w:rPr><w:b/></w:rPr>" if heading else ""
  return (f'<w:p><w:pPr><w:pStyle w:val="{style}"/>{keep}{align}</w:pPr>'
          f'<w:r>{emphasis}<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>')


def table(rows):
  n = len(rows[0])
  if (not 2 <= n <= 6 or len(rows)<2 or not all(rows[0])
      or any(len(row)!=n or not any(row) for row in rows)):
    raise ValueError("tables need 2-6 named columns, a data row and equal row widths")
  numeric = [all(re.fullmatch(r"[+−$€£.,%()\s\d×/<>±–-]+", s or "-") for s in col[1:])
             for col in zip(*rows)]
  weights = [min(42, max(13, max(map(len, col)))) for col in zip(*rows)]
  widths = [1000+(WIDTH-1000*n)*k//sum(weights) for k in weights]
  widths[-1] += WIDTH-sum(widths)
  borders = "".join(f'<w:{k} w:val="single" w:sz="5" w:color="D9D9D9"/>'
                    for k in ("top", "left", "bottom", "right", "insideH", "insideV"))
  margins = "".join(f'<w:{k} w:w="80" w:type="dxa"/>' for k in ("top","left","bottom","right"))
  grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
  parts = [f'<w:tbl><w:tblPr><w:tblW w:w="{WIDTH}" w:type="dxa"/>'
           f'<w:tblBorders>{borders}</w:tblBorders><w:tblLayout w:type="fixed"/>'
           f'<w:tblCellMar>{margins}</w:tblCellMar></w:tblPr><w:tblGrid>{grid}</w:tblGrid>']
  for i,row in enumerate(rows):
    parts.append("<w:tr>" if i else "<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>")
    shade = '' if i else '<w:shd w:val="clear" w:fill="E5EDF3"/>'
    for j,value in enumerate(row):
      cell = paragraph(value, "Cell", i==0, numeric[j])
      parts.append(f'<w:tc><w:tcPr><w:tcW w:w="{widths[j]}" w:type="dxa"/>{shade}'
                   f'<w:vAlign w:val="top"/></w:tcPr>{cell}</w:tc>')
    parts.append("</w:tr>")
  return "".join(parts)+"</w:tbl>"


def render(title, body):
  if (not all(isinstance(s,str) and s.strip() for s in (title,body))
      or len(title)>200 or len(body)>64000 or re.search(r"[\n\r\t]",title)
      or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]",title+body)):
    raise ValueError("provide a single-line title and plain report text without control characters")
  lines = body.replace("\r\n","\n").replace("\r","\n").split("\n")
  if len(lines)>800:
    raise ValueError("report exceeds 800 lines")
  nodes = [paragraph(title,"Title")]
  expected = [title]
  rows = []
  for line in lines+[""]:
    if "\t" in line:
      cells = [s.strip() for s in line.split("\t")]
      rows.append(cells)
      expected.extend(cells)
      continue
    if rows:
      nodes.append(table(rows))
      rows = []
    if line.strip():
      heading = line.startswith("## ")
      text = (line[3:] if heading else line).strip()
      if not text:
        raise ValueError("empty heading")
      expected.append(text)
      nodes.append(paragraph(text,"Heading1" if heading else "Normal"))
  section = ('<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
             '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
             'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')
  doc = f'<w:document xmlns:w="{W}"><w:body>'+"".join(nodes)+section+"</w:body></w:document>"
  def relationship(kind, target):
    return (f'<Relationships xmlns="{PKG}/relationships">'
            f'<Relationship Id="rId1" Type="{R}/{kind}" Target="{target}"/></Relationships>')
  types = (f'<Types xmlns="{PKG}/content-types">'
           '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
           '<Default Extension="xml" ContentType="application/xml"/>'
           f'<Override PartName="/word/document.xml" ContentType="{WORD}.document.main+xml"/>'
           f'<Override PartName="/word/styles.xml" ContentType="{WORD}.styles+xml"/></Types>')
  out = BytesIO()
  with zipfile.ZipFile(out,"w") as z:
    for name,data in (("[Content_Types].xml",types), ("_rels/.rels",relationship("officeDocument","word/document.xml")),
                      ("word/_rels/document.xml.rels",relationship("styles","styles.xml")),
                      ("word/styles.xml",styles()), ("word/document.xml",doc)):
      z.writestr(zipfile.ZipInfo(name), data.encode("utf8"), compress_type=zipfile.ZIP_DEFLATED)
  with zipfile.ZipFile(out) as z:
    root = ET.fromstring(z.read("word/document.xml"))
    if [t.text or "" for t in root.iter("{"+W+"}t")] != expected or z.testzip():
      raise ValueError("Word content changed during packaging")
  return out.getvalue()


def publish(path, payload, signature, previous):
  """Run in the task, under the same absolute path rules as file tools."""
  import base64
  import hashlib
  import os
  import secrets
  import stat

  raw = base64.b64decode(payload, validate=True)
  if hashlib.sha256(raw).hexdigest() != signature:
    raise ValueError("document transfer was incomplete")
  parts = path[1:].split("/")
  directory = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
  parent = os.open("/", directory)
  name = parts[-1]
  temp = ".word-"+secrets.token_hex(12)
  created = False
  try:
    for part in parts[:-1]:
      try:
        child = os.open(part, directory, dir_fd=parent)
      except FileNotFoundError:
        os.mkdir(part, 0o755, dir_fd=parent)
        child = os.open(part, directory, dir_fd=parent)
      os.close(parent)
      parent = child
    fd = os.open(temp, os.O_RDWR|os.O_CREAT|os.O_EXCL, 0o644, dir_fd=parent)
    created = True
    with os.fdopen(fd, "w+b") as f:
      f.write(raw)
      f.seek(0)
      if f.read() != raw:
        raise ValueError("document write was incomplete")
    if previous is None:
      os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
    else:
      info = os.stat(name, dir_fd=parent, follow_symlinks=False)
      if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size>65536:
        raise ValueError("existing document changed")
      old = os.open(name, os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW, dir_fd=parent)
      with os.fdopen(old,"rb") as src:
        if not os.path.samestat(info, os.fstat(old)) or hashlib.sha256(src.read(65537)).hexdigest()!=previous:
          raise ValueError("document changed outside write_report")
      os.replace(temp, name, src_dir_fd=parent, dst_dir_fd=parent)
      created = False
  finally:
    if created:
      os.unlink(temp,dir_fd=parent)
    os.close(parent)
  print("Saved DOCX", signature)


def command(path, title, body, previous):
  raw = render(title, body)
  if len(raw)>65536:
    raise ValueError("compressed report exceeds 64 KiB, use a document library")
  signature = sha256(raw).hexdigest()
  args = (path, base64.b64encode(raw).decode("ascii"), signature, previous)
  code = inspect.getsource(publish) + f"""
try:
  publish(*{args!a})
except (ValueError, OSError) as exc:
  print('Document not saved. Check path, template or existing file.', type(exc).__name__, str(exc)[:160])
  raise SystemExit(1)
"""
  return "python3 -IBS -c "+shlex.quote(code),signature
