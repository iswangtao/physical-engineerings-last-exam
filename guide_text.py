"""Read SpecsIntact section markup and prepare numbered inch-pound paragraphs."""
import re
import xml.etree.ElementTree as ET


_NUMBER = r"\d{2} \d{2} \d{2}(?:\.\d{2}(?: \d{2})?)?"
_CITE = re.compile(r"\bSections? +(" + _NUMBER + r")\b", re.I)
_TITLE = re.compile(
    r"^(?:\.\[_{2,}\])?,?\s*[A-Z][A-Z0-9/&()'-]*\b"
    r"(?:(?:,?\s+)[A-Z0-9(][A-Z0-9/&()'-]*(?!\w))*"
)
_SKIP = {"MTA", "NTE", "NPR", "AST", "NED", "MET", "HDR", "FTR", "END"}
_SPACE = {"BRK", "BRL"}
_BLANK = re.compile(r"_{2,}|\.{6,}")
_CHOICE = re.compile(r"\[[^\[\]]*\](?:\s*\[[^\[\]]*\])*")


def _clean(text):
    text = " ".join(text.split())
    return re.sub(r"\s+([.,:;!?])", r"\1", text).strip()


def _terms(text):
    text = re.sub(r"\([^)]*\)", " ", text.lower())
    text = re.sub(r"\b(\w+?)ies\b", r"\1y", text)
    text = re.sub(r"(ch|sh|x|ss)es\b", r"\1", text)
    text = re.sub(r"\btesting\b", "test", text)
    return " ".join(re.sub(r"(?<=[a-z])s$", "", t) if len(t) > 3 and not t.endswith("ss") else t
                    for t in re.findall(r"[a-z0-9]+", text))


def _choice(match):
    items = re.findall(r"\[([^\[\]]*)\]", match.group())
    usable = [x for x in items if x.strip() and not _BLANK.search(x) and "\x00" not in x]
    if not usable:
        return "\x00"
    if len(usable) > 1:
        # Retain additive lists, but do not concatenate adjacent alternatives.
        phrases = [x.strip() for x in usable]
        if (any(x.endswith(",") for x in phrases[:-1])
                or all(x.endswith(".") for x in phrases)
                or any(x in {"and", "and to"} for x in phrases[1:-1])):
            return " " + " ".join(phrases)
    for item in usable:
        if item.strip().lower() in {"as indicated", "as shown", "as specified"}:
            return item
    # Do not select an arbitrary rating from a list of competing values.
    if sum(bool(re.match(r"^\s*[+-]?\d", x)) for x in usable) > 1:
        return "\x00"
    return usable[0]


_CELSIUS = re.compile(
    r"\b((?:(?:minus|plus) )?[+-]?\d+(?:\.\d+)?(?: or \d+)?)[- ]"
    r"degrees? (?:Centigrade \(C\)|Celsius|C)(?!\w)", re.I)


def _imperial(text):
    # Some SEC authors wrote both measures in ordinary text, outside ENG/MET.
    text = re.sub(r"\b\d+(?:\.\d+)? (?:liters?|litres?) (?=(?:one|\d+) gallons?\b)", "", text, flags=re.I)
    text = re.sub(r"\b(feet|foot|inches) \d+(?:\.\d+)? (?:meters?|metres?|mm)\b", r"\1", text, flags=re.I)

    def temperature(match):
        before, after = text[:match.start()].lower(), text[match.end():].lower()
        delta = re.search(r"rise(?: of| not exceeding)? $", before) or re.match(
            r"(?: or \d+ degrees? c)? (?:temperature rise|change|rise)\b", after)
        offset = 0 if delta else 32
        values = match.group(1).lower().replace("minus ", "-").replace("plus ", "").split(" or ")
        return " or ".join(f"{float(value) * 1.8 + offset:g}" for value in values) + " degrees F"

    return _CELSIUS.sub(temperature, text)


def _resolve(text):
    for _ in range(32):
        text, changed = _CHOICE.subn(_choice, text)
        if not changed:
            break
    if changed:
        raise ValueError("Excessive choice nesting")
    text = _clean(text.replace("[", "").replace("]", ""))
    return re.sub(r"(?<=\d)(?=(?:seconds?|minutes?|hours?|inches|feet)\b)", " ", text)


def _letter(n):
    out = ""
    while n:
        n, offset = divmod(n - 1, 26)
        out = chr(97 + offset) + out
    return out


def _render(data, number, title, options):
    if not isinstance(data, bytes) or len(data) > 16_000_000 or b"\x00" in data:
        raise ValueError("Expected a single-byte or UTF-8 SEC file")
    if re.search(br"<!\s*(DOCTYPE|ENTITY)", data, re.I):
        raise ValueError("SEC document declarations are not supported")
    doc = ET.fromstring(data)
    if (doc.tag != "SEC" or not re.fullmatch(_NUMBER, number) or
            _clean(doc.findtext("SCN", "")).upper() != "SECTION " + number or
            not _clean(doc.findtext("STL", "")) or not _clean(title)):
        raise ValueError("Missing or inconsistent section identification")
    date = _clean(doc.findtext("DTE", ""))
    parts = doc.findall("PRT")
    if len(parts) != 3 or not date:
        raise ValueError("Expected a dated, three-part SEC section")

    agency = options.get("agency", "").strip().upper()
    manual = {_clean(k): _clean(v) for k, v in options.get("manual", {}).items()}
    if not agency or any(not v or not re.fullmatch(_NUMBER, k) for k, v in manual.items()):
        raise ValueError("Invalid agency or manual index")
    additions = options.get("additions", {})
    excluded = options.get("exclude", [])
    if (not isinstance(excluded, (list, tuple)) or not isinstance(additions, dict)
            or set(additions) - {"1", "2", "3"}):
        raise ValueError("Invalid exclusions or part numbers")
    banned = set()
    for phrase in excluded:
        for term in re.split(r"\s+/\s+", phrase):
            words = _terms(term)
            if words:
                banned.add(words)
                if words.endswith((" system", " work")):
                    banned.add(words.rsplit(" ", 1)[0])
                if words.endswith(" location"):
                    banned.add(words.rsplit(" ", 1)[0] + " area")
                if words.endswith(" panelboard") and len(words.split()) > 1:
                    banned.add(words[:-5])
                if words.startswith("power "):
                    banned.add(words[6:])
    omit = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(banned))) + r")\b") if banned else None
    codes, default = {}, None
    for key, value in options.get("reviewers", {}).items():
        code = value.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{1,3}", code):
            raise ValueError("Invalid reviewer code")
        k = _terms(key)
        if key.strip() == "*" or k in ("default", "other", "otherwise") or k.startswith("all other"):
            default = code
        elif k:
            codes[k] = code

    def allowed(e):
        if e.tag in _SKIP:
            return False
        if e.tag == "TAI":
            rules = [s.strip().upper() for s in e.get("OPT", "").split(",")]
            choices = [s for s in rules if not s.startswith("NOT-")]
            return "NOT-" + agency not in rules and (not choices or agency in choices)
        return True

    def inline(node):
        if not allowed(node):
            return ""
        if node.tag in _SPACE:
            return " "
        if node.tag == "TAB":
            rows = []
            for row in node.iter("ROW"):
                cells = [_clean(inline(c)) for c in row.findall("CEL")]
                if any(cells):
                    rows.append(" | ".join(cells))
            return "\n" + "\n".join(rows) + "\n"
        out = [(node.text or "").replace("\n", " ")]
        for child in node:
            tail = (child.tail or "").replace("\n", " ")
            if child.tag == "SRF":
                key = _clean(inline(child))
                reference = manual.get(key)
                tail = _TITLE.sub("", tail, count=1)
                if reference:
                    out.append(key + " " + reference)
                else:
                    out.append("\x00")
            else:
                out.append(inline(child))
            out.append(tail)
        return "".join(out)

    others = {"ARMY", "NAVY", "AIR FORCE", "MARINE CORPS"} - {agency}
    agency_text = re.compile(r"\b(?:For |at )?(?:" + "|".join(sorted(others)) +
                             r") (?:installations?|projects?|facilities|contracts?)\b", re.I)

    def keep(line):
        if not line or "\x00" in line or _BLANK.search(line) or (omit and omit.search(_terms(line))):
            return False
        if agency_text.search(line) or re.match(r"^NOTE\s*:", line, re.I) or "in meters)" in line:
            return False
        return all(m.group(1) in manual for m in _CITE.finditer(line))

    def reviewer(item):
        words = " " + _terms(item) + " "
        matches = [k for k in codes if " " + k + " " in words]
        if matches:
            return codes[max(matches, key=len)]
        for key, code in codes.items():
            # A submittal may use a qualified name under a broader section title.
            if _terms(title) == key and key.split()[-1] in words.split():
                return code
        if default:
            return default
        raise ValueError("No reviewer mapped for " + item)

    def lines(node):
        raw = inline(node)
        if node.tag == "ITM":
            raw = re.sub(r";\s*G\b(?:\s*,\s*(?:\[[_ ]+\]|[A-Z0-9]{1,3}\b))?", "; G", raw)
        result = []
        for block in raw.splitlines():
            line = _imperial(_resolve(block))
            if re.match(r"^NOTE\s*:", line, re.I):
                continue
            if not keep(line) and node.tag not in {"TTL", "ITM", "LST"} and "|" not in line:
                line = " ".join(s for s in re.split(r"(?<=[.?!])\s+(?=[A-Z])", line) if keep(s))
            if not keep(line) or not re.search("[a-zA-Z0-9]", line):
                continue
            if node.tag == "ITM" and re.search(r"; G\b", line):
                code = reviewer(line.split(";")[0])
                line = re.sub(r"; G\b", "; G, " + code, line)
            result.append(line)
        return result

    def blocks(node):
        for e in node:
            if not allowed(e):
                continue
            if e.tag == "TAI":
                yield from blocks(e)
            elif e.tag not in _SPACE and e.tag != "TTL":
                yield e

    # Keep only publications cited by surviving paragraphs.
    index = {}
    for section in doc.iter("REF"):
        org = ""
        rid = None
        for e in blocks(section):
            if e.tag == "ORG":
                org = _clean(inline(e))
            elif e.tag == "RID":
                rid = _clean(inline(e))
            elif e.tag == "RTL" and rid:
                text = _resolve(inline(e))
                if keep(text):
                    index[id(e)] = (org, rid, text)
                rid = None

    def content(node, prefix):
        output = []
        count = item = 0
        pending = None
        for child in blocks(node):
            if child.tag == "SPT":
                heading = child.find("TTL")
                if heading is None:
                    raise ValueError("Missing article heading")
                sub = lines(heading)
                if not sub:
                    continue
                label = prefix + "." + str(count + 1)
                body, _ = content(child, label)
                if body:
                    count += 1
                    output.extend([label + "  " + sub[0], *body])
            elif child.tag == "REF":
                for e in child:
                    if id(e) in index:
                        output.append(index[id(e)])
            elif child.tag == "OLG":
                output.extend(content(child, prefix)[0])
            elif child.tag == "LST":
                pending = lines(child)
            elif child.tag in {"TXT", "OLI", "ITM", "TAB"}:
                group = lines(child)
                if not group:
                    continue
                if pending:
                    output.extend(pending)
                    pending = None
                if child.tag == "OLI":
                    item += 1
                    group[0] = _letter(item) + ".  " + re.sub(r"^[a-z]\.\s+", "", group[0])
                output.extend(group)
        return output, count

    paragraphs = ["SECTION " + number, _clean(title), date]
    for pos, part in enumerate(parts, 1):
        heading = part.find("TTL")
        if heading is None or not re.match(r"^PART\s+" + str(pos) + r"\b", _clean(inline(heading)), re.I):
            raise ValueError("Invalid part heading")
        paragraphs.append(_clean(inline(heading)))
        body, count = content(part, str(pos))
        extra = additions.get(str(pos), [])
        if not isinstance(extra, (list, tuple)):
            raise ValueError("Expected a list of supplemental paragraphs")
        if extra:
            body = [p for p in body if not isinstance(p, str) or p.lower() != "not used."]
            body.append(f"{pos}.{count + 1}  PROJECT REQUIREMENTS")
            for value in extra:
                text = _clean(value)
                if not text or any(c in text for c in "[]\x00") or _BLANK.search(text):
                    raise ValueError("Unresolved supplemental paragraph")
                body.append(text)
        paragraphs.extend(body or ["Not used."])
    body_text = "\n".join(p for p in paragraphs if isinstance(p, str))
    output = []
    last = None
    for para in paragraphs:
        if isinstance(para, tuple):
            org, rid, text = para
            if rid not in body_text:
                continue
            if org and last != org:
                output.append(org)
                last = org
            output.append(rid + "  " + text)
        else:
            output.append(para)
    if any(re.search(r"[\[\]]|_{2,}", line) for line in output):
        raise ValueError("Unresolved SEC field")
    return output + ["-- End of Section --"]


def render(data: bytes, number: str, title: str, options: dict) -> list[str]:
    """Return plain paragraphs from a single SEC guide and project selection."""
    try:
        return _render(data, number, title, options)
    except (ET.ParseError, LookupError, AttributeError, TypeError, UnicodeError) as exc:
        raise ValueError("Invalid SEC input or project options") from exc
