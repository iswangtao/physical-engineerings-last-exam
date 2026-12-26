"""Read-only structural checks executed inside the task container."""

import inspect
import posixpath
import shlex


def binary_hint(path: str) -> str:
  """Explain how to create a binary file without writing text over it."""
  ext = posixpath.splitext(path)[1].lower()
  for extensions, method in (
      (".docx .docm .doc .odt", "a document MCP tool or python-docx"),
      (".xlsx .xlsm .xls .ods", "a spreadsheet MCP tool or openpyxl"),
      (".pptx .pptm .ppt .odp", "a presentation MCP tool or python-pptx"),
      (".zip .ifczip", "Python zipfile with explicit member paths"),
      (".gz .tgz .tar .bz2 .xz", "the appropriate Python archive library"),
      (".pdf", "a PDF exporter or reportlab"),
      (".png .jpg .jpeg .gif .tif .tiff .webp", "an image exporter or Pillow"),
      (".dwg .rvt .skp", "a compatible CAD exporter"),
  ):
    if ext in extensions.split():
      return (
          f"{ext} is a binary format. Use {method} if available in the task "
          "environment. Run code with bash and reopen the result to verify it."
      )
  return ""


def inspect_deliverables(paths, originals=None):
  """Check named paths without executing code or extracting archive members."""
  import hashlib
  import json
  import os
  from pathlib import Path
  import re
  import stat
  import xml.etree.ElementTree as ET
  import zipfile

  def short(value, limit=160):
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[:limit] + "..."

  def listing(names):
    if not names:
      raise ValueError("no nonempty files besides metadata or placeholders")
    roots = sorted({name.split("/", 1)[0] for name in names})
    return (
        f"{len(names)} nonempty files, roots={short(roots[:8], 140)}, "
        f"members={short(names[:8], 260)}"
    )

  def useful(name):
    return not any(
        part in (".keep", ".gitkeep", ".DS_Store", "__MACOSX", ".git")
        or part.startswith("._") for part in name.split("/")
    )

  def directory(path):
    names = []
    seen = 0
    for base, dirs, files in os.walk(path):
      seen += len(dirs) + len(files)
      if seen > 4000:
        raise ValueError("too many entries to check here, specify individual files")
      dirs[:] = sorted(d for d in dirs if useful(d))
      for name in sorted(files):
        item = Path(base) / name
        if (useful(name) and not item.is_symlink() and item.is_file()
            and item.stat().st_size):
          names.append(item.relative_to(path).as_posix())
    return listing(names)

  office = {
      ".docx": ("word/document.xml", "document"),
      ".xlsx": ("xl/workbook.xml", "workbook"),
      ".pptx": ("ppt/presentation.xml", "presentation"),
  }
  for ext, spec in list(office.items()):
    office[ext[:-1] + "m"] = spec

  def package(path, ext):
    with zipfile.ZipFile(path) as archive:
      members = archive.infolist()
      names, seen = [], set()
      for item in members:
        name = item.filename
        if (name.startswith("/") or "\\" in name or ".." in name.split("/")
            or re.match(r"^[A-Za-z]:", name) or stat.S_ISLNK(item.external_attr >> 16)):
          raise ValueError(f"unsafe member {short(name)}")
        if name in seen:
          raise ValueError(f"duplicate member {short(name)}")
        seen.add(name)
        if not item.is_dir() and item.file_size and useful(name):
          names.append(name)
      summary = listing(names)
      total = sum(item.file_size for item in members)
      if len(members) <= 3000 and total <= 64 * 1024**2:
        bad = archive.testzip()
        if bad is not None:
          raise ValueError(f"CRC failure in {short(bad)}")
      else:
        summary += " (large archive, CRC not tested)"
      if ext in office:
        main, tag = office[ext]
        for part, expected in (("[Content_Types].xml", "Types"), (main, tag)):
          if part not in names:
            raise ValueError(f"missing Office part {part}")
          if archive.getinfo(part).file_size > 8 * 1024**2:
            summary += f" ({part} too large to parse)"
            continue
          root = ET.fromstring(archive.read(part))
          if root.tag.rsplit("}", 1)[-1] != expected:
            raise ValueError(f"invalid root element in {part}")
        if tag == "workbook":
          sheets = [n for n in names if re.fullmatch(r"xl/worksheets/[^/]+\.xml", n)]
          if not sheets:
            raise ValueError("workbook contains no worksheets")
          summary = f"{len(sheets)} worksheet(s), " + summary
        if tag == "presentation":
          slides = [n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
          if not slides:
            raise ValueError("presentation contains no slides")
          summary = f"{len(slides)} slide(s), " + summary
        if tag == "document" and archive.getinfo(main).file_size <= 8 * 1024**2:
          text = short(" ".join(root.itertext()))
          if not text and not any(n.startswith("word/media/") for n in names):
            raise ValueError("document has no text or embedded media")
          summary = f"document text={text!r}, " + summary
      return summary

  def check(path):
    if path.is_symlink():
      raise ValueError("symlink, deliver a regular file")
    if path.is_dir():
      return directory(path)
    if not path.is_file():
      raise ValueError("missing or not a regular file")
    size = path.stat().st_size
    if not size:
      raise ValueError("empty file")
    key = str(path)
    if (originals and key in originals and size <= 8 << 20
        and hashlib.sha256(path.read_bytes()).hexdigest() == originals[key]):
      raise ValueError("unchanged starter file. Complete the requested work and save it here")
    ext = path.suffix.lower()
    prefix = f"{size} bytes, "
    if ext in office or ext in (".zip", ".ifczip", ".odt", ".ods", ".odp"):
      return prefix + package(path, ext)
    with path.open("rb") as f:
      head = f.read(4096)
      f.seek(max(0, size - 4096))
      tail = f.read()
    magic = {
        ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",),
        ".gif": (b"GIF87a", b"GIF89a"), ".tif": (b"II*\x00", b"MM\x00*"),
        ".gz": (b"\x1f\x8b",), ".xz": (b"\xfd7zXZ\x00",), ".bz2": (b"BZh",),
        ".doc": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
    }
    kind = {".jpeg": ".jpg", ".tiff": ".tif", ".tgz": ".gz",
            ".xls": ".doc", ".ppt": ".doc"}.get(ext, ext)
    if kind in magic:
      if not head.startswith(magic[kind]):
        raise ValueError(f"bad {ext} signature")
      return prefix + f"{ext} signature present"
    if ext == ".pdf":
      if not head.startswith(b"%PDF-") or b"%%EOF" not in tail:
        raise ValueError("bad PDF header or missing EOF marker")
      return prefix + "PDF header and EOF present"
    if ext == ".ifc":
      if b"ISO-10303-21;" not in head or b"END-ISO-10303-21;" not in tail:
        raise ValueError("missing IFC STEP envelope")
      return prefix + "IFC STEP envelope present"
    if ext in (".py", ".json"):
      if size > 8 * 1024**2:
        raise ValueError("too large for syntax check, verify separately")
      raw = path.read_bytes()
      if ext == ".py":
        compile(raw, str(path), "exec", dont_inherit=True)
        prefix += "syntax OK, "
      else:
        data = json.loads(raw)
        prefix += f"JSON {type(data).__name__}, "
    if b"\x00" in head:
      if ext in (".csv", ".tsv", ".md", ".txt", ".py"):
        raise ValueError("binary content in a text file, check encoding")
      return prefix + "binary, format not checked"
    if size <= len(head) and not head.strip():
      raise ValueError("only whitespace")
    return prefix + "preview=" + repr(short(head.decode("utf-8-sig", "replace")))

  rows = []
  failed = not paths
  for name in paths:
    try:
      if not name:
        raise ValueError("empty path")
      detail = check(Path(name))
      rows.append(f"OK {short(name)!r} {detail}")
    except Exception as exc:
      rows.append(f"FAIL {short(name)!r} {type(exc).__name__}: {short(exc)}")
      failed = True
  print("CHECK FAILED" if failed else "CHECK OK")
  for row in rows:
    print(row)
  return int(failed)


def build_command(paths: list[str], originals: dict[str, str] | None = None) -> str:
  """Send the checker and literal path strings, never task code, to Python."""
  args = ([str(path) for path in paths], originals)
  program = inspect.getsource(inspect_deliverables)
  program += f"\nraise SystemExit(inspect_deliverables(*{args!a}))"
  return "python3 -IBS -W ignore::SyntaxWarning -c " + shlex.quote(program)
