"""Session-local checks for project evidence, handoff and failed tool calls."""

import base64
from collections import Counter, deque
import hashlib
import inspect
import re
import shlex


# Use only explicit output paths in the brief. A basename in a records system
# may refer to an MCP folder rather than a local file.
_OUTPUT = re.compile(
    r"(?:\b(?:save(?:d)?|submit|deliver|write|put|export|return|create|generate|"
    r"produce|output|store|place|leave)\b"
    r"(?:\s+(?:it|the|your|final|finished|memo|record|letter|answer|deliverable|"
    r"report|response|document|file|work|as|to|at|in|under)){0,6}\s+"
    r"|\b(?:script|file|document|package|deliverable)\s+(?:at|as)\s+)"
    r"[*`\x22']*(?P<path>(?:[\w./-]+/)?[\w.-]+\."
    r"(?:zip|tar|tgz|gz|docx|docm|doc|xlsx|xlsm|xls|ods|csv|tsv|pptx|pptm|ppt|pdf|"
    r"ifc|dxf|dwg|step|stp|stl|obj|glb|gltf|py|json|jsonl|xml|yaml|yml|toml|txt|md|"
    r"rtf|html|htm|png|jpg|jpeg|tif|tiff|svg|shp|geojson|kml|kmz|dat|inp|out|mat|"
    r"nc|h5|hdf5|parquet|log))(?=[^\w-]|$)",
    re.I,
)


def output_paths(brief, workdir):
  """Select candidates for a read-only postflight. Never infer answer content."""
  paths = []
  for match in _OUTPUT.finditer(brief):
    path = match['path']
    before = brief[max(0, match.start() - 60):match.start()].lower()
    if re.search(r"\b(?:optional|optionally|you may)\b[^.\n]*$", before):
      continue
    if '..' in path.split('/') or len(path) > 1024:
      continue
    if path.startswith('/') and not path.startswith(
        (workdir.rstrip('/') + '/' if workdir != '/' else '/workspace/',
         '/filesystem/', '/app/files/')
    ):
      continue
    if path not in paths:
      paths.append(path)
  # A relative path in a brief may be relative to a named project root.
  absolute = [p for p in paths if p.startswith('/')]
  paths = [p for p in paths if p.startswith('/') or not any(
      a.endswith('/' + p) for a in absolute)]
  if not paths and re.search(r"\bsave\b[^.\n]{0,90}\bunder\s+[`*]*output/", brief, re.I):
    paths.append('output/')
  return paths[:12]


class RepeatCommand:
  """Notice identical shell failures even when reads or writes intervene."""

  WINDOW = 8
  THRESHOLD = 3
  LOCAL = frozenset({
      "bash", "inspect_records", "check_delivery", "check_geometry", "check_tables",
      "read_file", "write_file", "edit_file", "view_image",
  })

  def __init__(self):
    self._recent = deque(maxlen=self.WINDOW)
    self._reported = set()

  @staticmethod
  def _signature(name, args, result):
    if name != "bash" or not isinstance(args, dict) or not isinstance(result, str):
      return None
    command = args.get("command")
    if not isinstance(command, str) or not command.strip():
      return None
    status = re.match(r"exit code (-?[1-9]\d*)\r?(?:\n|$)", result)
    if not status or status[1] == "124":
      return None
    if re.search(r"\b(?:timed? out|timeout(?:expired|error)?)\b|"
                 r"\[\.\.\. \d+ characters cut \.\.\.\]", result, re.I):
      return None
    return tuple(hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).digest()
                 for text in (command, result))

  def observe(self, name: str, args: dict, result: str) -> str:
    """Run after the tool completes and before any hints are added to its result."""
    if name not in self.LOCAL:
      return ""
    key = self._signature(name, args, result)
    self._recent.append(key)
    if key is None or key in self._reported or self._recent.count(key) < self.THRESHOLD:
      return ""
    self._reported.add(key)
    if "ModuleNotFoundError:" in result or "ImportError:" in result:
      tip = ("Check the interpreter and reproduce the import in isolation. "
             "Use installed alternatives or the standard library if a dependency is absent.")
    else:
      tip = ("Test the first failing assumption separately. Check the actual inputs "
             "and whether edits changed the file being used. Try a different method "
             "if the failure persists.")
    return (f"\n[Identical command and failure {self.THRESHOLD} times in the last "
            f"{self.WINDOW} local actions] {tip}")


class Attempts:
  """Count recurring error causes across different calls and script rewrites."""

  def __init__(self):
    self.counts = Counter()
    self.streak = 0
    self.previous = None

  def observe(self, name, result):
    if not re.match(r"error:|exit code (?!0\b)|CHECK FAILED", result, re.I):
      self.streak = 0
      return ""
    errors = re.findall(r"(?m)^([\w.]+(?:Error|Exception):[^\n]{0,200})", result)
    if re.search(r"no such file|file (?:not found|missing)|FileNotFoundError|does not exist", result, re.I):
      key = "missing path"
      tip = ("List the parent directory with inspect_records or use the supplied "
             "MCP search tools. Copy an actual path and check case. Stop guessing filenames.")
    elif errors and errors[-1].startswith(("ImportError", "ModuleNotFoundError", "AttributeError", "TypeError")):
      key = errors[-1]
      tip = ("Inspect installed modules with pkgutil.iter_modules, dir() and "
             "inspect.signature. Run a minimal API example before rebuilding.")
    else:
      key = errors[-1] if errors else name + result[:180]
      tip = ("Isolate the smallest failing step. Change the approach and test "
             "it before rerunning the full command.")
    self.streak = self.streak + 1 if self.previous == key else 1
    self.previous = key
    self.counts[key] += 1
    n = self.counts[key]
    if n < 2:
      return ""
    return f"\n[Repeated failure {n}] {tip}"


_PROTECTED = re.compile(
    r"(?:^|[\W_])(?:tests?|testing|verifiers?|graders?|grading|evals?|evaluation|oracle|"
    r"rubrics?|scoring|scorers?|scores?|answers?|ground[ _-]?truth|hidden|__pycache__|"
    r"secrets?|keys?|passwords?|passwd|credentials?|tokens?|api[ _-]?keys?|private|"
    r"oauth|auth|ssh|login|env|cookies?|config|id[ _-](?:rsa|ed25519))(?:[\W_]|$)", re.I)
_REF = r'(?:`[^`\r\n]{1,512}`|"[^"\r\n]{1,512}"|\x27[^\x27\r\n]{1,512}\x27|[\w./-]{1,512})'
_PROJECT = re.compile(
    r"\b(?:working in|work in|project (?:directory|root|folder)(?: is|:)?|"
    r"(?:project )?(?:documents|files|materials) are (?:in|under))\s+"
    r"(?:\*\*)?(?P<root>" + _REF + r")", re.I)
_READ = re.compile(
    r"\b(?:read(?:\*\*)?\s+(?:\*\*)?(?P<after>" + _REF + r")(?:\*\*)?"
    r"(?:\s+there)?\s+(?:\*\*)?first\b|"
    r"(?:first,?\s+read|start by reading)\s+(?:\*\*)?(?P<before>" + _REF + r")"
    r"(?:\*\*)?(?=[\s,.;:)]|$))", re.I)


def _safe_name(path):
  parts = path.split("/")
  return (len(path) <= 1024 and len(parts) <= 32 and all(
      re.fullmatch(r"\w[\w .()-]{0,254}", part)
      and not part.endswith((" ", ".")) and not _PROTECTED.search(part)
      for part in parts))


def _project_dir(path):
  return (path.startswith("/") and path not in ("/", "/app")
          and path.split("/", 2)[1] not in (
              "bin", "boot", "dev", "etc", "lib", "proc", "root", "run", "sbin", "sys", "usr"))


def _unquote(ref):
  return ref[1:-1] if ref.startswith(("`", '"', "'")) else ref.removesuffix(".")


def _local(ref, workdir):
  """Convert an explicit path only. Never search the inventory for a basename."""
  if ref.startswith("/"):
    if not workdir or not (ref == workdir or ref.startswith(workdir + "/")):
      return None
    ref = ref[len(workdir):].removeprefix("/")
    if not ref:
      return ""
  return ref.removeprefix("./")


def project_root(brief, workdir, paths):
  """Use an explicit nested work directory corroborated by the delivery path."""
  base = workdir.rstrip("/")
  if not _project_dir(base) or not _safe_name(base[1:]):
    return None
  start = re.match(r"\s*(?:you are working in|work in|project (?:directory|root) is)\s+"
                   r"(?P<path>" + _REF + r")(?=[\s.,;:]|$)", brief, re.I)
  if not start:
    return None
  root = _unquote(start["path"]).removesuffix("/")
  if not root.startswith(base + "/") or not _safe_name(root[1:]):
    return None
  targets = [p for p in paths if p.startswith("/")]
  if not targets or not all(p.startswith(root + "/") for p in targets):
    return None
  for match in _PROJECT.finditer(brief):
    other = _unquote(match["root"]).removesuffix("/")
    if other.startswith("/") and other != root and not other.startswith(root + "/"):
      return None
  return root


def project_command(root, command):
  """Run only if the physical project directory matches the brief."""
  path = shlex.quote(root)
  return (f"builtin cd -P -- {path} && [[ $PWD == {path} ]] || "
          "{ echo 'Project directory unavailable' >&2; exit 1; }\n" + command)


def opening_records(brief, overview, workdir):
  """Return up to two explicit opening records relative to the task workdir."""
  if workdir is not None:
    workdir = workdir.rstrip("/")
    if not _project_dir(workdir) or not _safe_name(workdir[1:]):
      return []
  # Remove examples before considering directives and project anchors.
  brief = re.sub(r"(?ms)^ *(```|~~~).*?^ *\1[^\n]*", "", brief)
  first = _READ.search(brief)
  if not first:
    return []
  root = ""
  # Later material directories describe inputs below the opening scope.
  for match in _PROJECT.finditer(brief, 0, first.start()):
    token = match["root"]
    if "/" not in token and token[0] not in "`\x22'":
      continue  # A phrase such as "working in teams" gives no path.
    ref = _unquote(token).removesuffix("/")
    if not ref:
      return []
    folder = _local(ref, workdir)
    if folder is None or (folder and not _safe_name(folder)):
      return []
    if not folder or root == folder or root.startswith(folder + "/"):
      continue
    if root and not folder.startswith(root + "/"):
      return []  # No single project scope.
    root = folder

  files = overview["files"]
  result = []
  for match in _READ.finditer(brief):
    if match.start() > first.end() and _PROJECT.search(brief, first.end(), match.start()):
      break  # A later opener might be scoped to a different directory.
    if match["before"] and re.match(r"\s*(?:or\b|/)", brief[match.end():], re.I):
      continue
    before = brief[max(0, match.start() - 50):match.start()].rstrip("*")
    if re.search(r"\b(?:not|never|don't|avoid|optional(?:ly)?|may|needn't)\s*$", before, re.I):
      continue
    raw = _unquote(match["after"] or match["before"])
    name = _local(raw, workdir)
    if not name or not name.lower().endswith((".md", ".txt")):
      continue
    if root and not name.startswith(root + "/"):
      if raw.startswith("/"):
        continue
      name = root + "/" + name
    if not _safe_name(name):
      continue
    if "/" not in raw and not root and any(f.endswith("/" + name) for f in files):
      continue
    # A partial inventory is not evidence of absence. Only the exact requested
    # path can be probed, with a link-safe reader in the task container.
    if name not in files and not overview["partial"]:
      continue
    if name not in result:
      result.append(name)
    if len(result) == 2:
      break
  return result


def opening_command(name, limit=25, *, brief_sha256=None):
  """Open a relative text record and omit an exact copy of the supplied brief."""
  if not isinstance(name, str) or not _safe_name(name) or not name.lower().endswith((".md", ".txt")):
    raise ValueError("expected a visible project .md or .txt record")
  if brief_sha256 is not None and (
      type(brief_sha256) is not str or not re.fullmatch(r"[0-9a-f]{64}", brief_sha256)):
    raise ValueError("expected a lowercase SHA-256 hex digest")
  args = (str(name), max(1, min(100, int(limit))), brief_sha256)
  code = (inspect.getsource(_project_dir) + "\n" + inspect.getsource(_read_opening)
          + f"\nraise SystemExit(_read_opening(*{args!a}))")
  return "python3 -IBS -c " + shlex.quote(code)


def _read_opening(name, limit, brief_sha256=None):
  """Mirror record_reader line labels for a regular file opened by descriptor."""
  import hashlib
  import os
  import stat

  fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY)
  try:
    if not _project_dir(os.getcwd()):
      raise ValueError("project workdir required")
    parts = name.split("/")
    for index, part in enumerate(parts):
      mode = os.O_NONBLOCK if index + 1 == len(parts) else os.O_DIRECTORY
      child = os.open(part, os.O_RDONLY | os.O_NOFOLLOW | mode, dir_fd=fd)
      os.close(fd)
      fd = child
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
      raise ValueError("expected a regular file without links")
    with os.fdopen(fd, "rb", closefd=False) as source:
      data = source.read((1 << 20) + 1)
    if len(data) > 1 << 20 or b"\0" in data:
      raise ValueError("expected a text record of at most 1 MiB")
    print(f"Source {name!r}")
    if brief_sha256 is not None and hashlib.sha256(data).hexdigest() == brief_sha256:
      print("[identical to supplied brief]")
      return 0
    shown = used = 0
    for index, value in enumerate(data.decode("utf-8-sig", "replace").splitlines(), 1):
      if not value.strip():
        continue
      line = " ".join(f"line {index}: {value}".split())
      if len(line) > 900:
        line = line[:900] + " …"
      if shown == limit or used + len(line) > 12000:
        print(f"[more matches, continue with start={shown + 1}]")
        break
      print(line)
      used += len(line) + 1
      shown += 1
    if not shown:
      print("[no records on this page, 0 total matches]")
  except (OSError, ValueError) as exc:
    print(f"error: {type(exc).__name__}: {str(exc)[:300]}")
    return 1
  finally:
    os.close(fd)
  return 0


def first_sources(brief, overview):
  """Find a requested opening document or a complete, small drawing set."""
  files = overview["files"]
  if _READ.search(brief):
    records = opening_records(brief, dict(overview, partial=False), None)
    return (records[0] if records else None), []
  if overview["partial"] or not re.search(r"\b(?:drawings?|sheets?|plans?|PNGs?)\b", brief, re.I):
    return None, []
  images = [
      name for name in files
      if re.fullmatch(r"(?:inputs?|drawings?|sheets?)/[\w .()-]+\.(?:png|jpe?g|webp)", name, re.I)
  ]
  if len(images) > 8 or sum(files[i] for i in images) > 3 << 20:
    return None, []
  return None, images


class Drawings:
  """Attach drawings after complete tool groups. Never persist binary data."""

  def __init__(self):
    self.pending = []
    self.size = 0
    self.enabled = True

  def add(self, label, data):
    if not self.enabled:
      return "error: vision unavailable. Use local document or geometry tools."
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
      kind = 'png'
    elif data.startswith(b"\xff\xd8\xff"):
      kind = 'jpeg'
    elif data.startswith(b'RIFF') and data[8:12] == b'WEBP':
      kind = 'webp'
    else:
      return "error: expected a PNG, JPEG or WebP. Render the page in the task first."
    if len(self.pending) >= 16 or self.size + len(data) > 8 * 1024**2:
      return "error: request smaller crops or split the images across calls (8 MiB per turn)."
    self.size += len(data)
    encoded = base64.b64encode(data).decode("ascii")
    self.pending.extend([
        {"type": "text", "text": f"Drawing {str(label)[:300]}"},
        {"type": "image_url", "image_url": {"url": f"data:image/{kind};base64,{encoded}"}},
    ])
    return "Image attached after the tool results. Record dimensions, units and the sheet reference."

  def flush(self, messages):
    if self.pending:
      messages.append({"role": "user", "content": self.pending})
      self.pending = []
      self.size = 0

  @staticmethod
  def trim(messages, keep=1):
    groups = [m for m in messages if m["role"] == "user" and isinstance(m.get("content"), list)]
    for m in groups[:max(0, len(groups) - keep)]:
      labels = ", ".join(p["text"] for p in m["content"] if p["type"] == "text")
      m["content"] = f"[Images omitted. Reopen for measurements if needed. {labels}]"
    return len(groups) > keep
