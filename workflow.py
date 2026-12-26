"""Session-local checks for project evidence, handoff and failed tool calls."""

import base64
from collections import Counter
import re


# Use only explicit output paths in the brief. A basename in a records system
# may refer to an MCP folder rather than a local file.
_OUTPUT = re.compile(
    r"(?:\b(?:save(?:d)?|submit|deliver|write|put|export|return)\b"
    r"(?:\s+(?:it|the|your|final|finished|memo|record|letter|answer|deliverable|"
    r"report|response|document|file|work|as|to|at|in|under)){0,6}\s+"
    r"|\b(?:script|file|document|package)\s+at\s+)"
    r"[*`\x22']*(?P<path>(?:[\w./-]+/)?[\w.-]+\."
    r"(?:zip|docx|xlsx|pptx|pdf|ifc|py|json|csv|txt|md))(?=[^\w-]|$)",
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
  return paths[:8]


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


def first_sources(brief, overview):
  """Find a requested opening document or a complete, small drawing set."""
  files = overview["files"]
  first = re.search(
      r"\bread\s+[`*\x22']*([\w.-]+\.(?:txt|md))[`*\x22']*(?:\s+there)?\s+first\b",
      brief, re.I)
  if first:
    filename = first[1]
    matches = [name for name in files if name == filename or (
        name.endswith("/" + filename)
        and (not overview["partial"] or name.rsplit("/", 1)[0] in brief)
    )]
    return (matches[0] if len(matches) == 1 else None), []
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
