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
        delta = re.search(r"(?:rise|temperature change)(?: of| not exceeding)? $", before) or re.match(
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


def _generator_text(raw, selection):
    """Set the choices while alternatives still have their brackets."""
    if "\n" in raw:
        return "\n".join(_generator_text(line, selection) for line in raw.split("\n"))
    raw = " ".join(raw.split())
    raw = raw.replace("paintthe ", "paint the ")
    if selection["starter"] and raw.startswith("Provide maintenance free, sealed, lead-acid,"):
        raw = re.sub(r"\[\s*Battery configuration must be [^\]]+\]",
                     " Provide " + selection["starter"] + " V DC electric starting with two lead-acid "
                     "batteries and a float charger.", raw)
    if "ISO 8528" in raw and "performance Class[" in raw:
        def select(match):
            offered = re.findall(r"\[\s*(G\d+)\s*\]", match[1])
            if offered.count(selection["rating"]) != 1:
                raise ValueError("No unambiguous generator performance class in the guide")
            return "performance Class " + selection["rating"]
        raw, count = re.subn(r"performance Class((?:\s*\[\s*G\d+[^\[\]]*\])+)", select, raw)
        if count != 1:
            raise ValueError("Review guide class alternatives")
    if selection["duty"] == "standby":
        if raw.startswith("Decrease load to 100 percent of Service Load and operate "):
            return ""
        if "prime engine-generator sets" in raw and "standby engine-generator set" in raw:
            alternatives = re.findall(r"\[([^\[\]]+)\]", raw)
            chosen = [s for s in alternatives if "on a standby basis" in s]
            if len(chosen) != 1 or not _CHOICE.fullmatch(raw):
                raise ValueError("Review standby service alternatives")
            raw = chosen[0]
        raw = re.sub(r"\b\d+ percent for prime applications and (?=\d+ percent for standby)", "", raw)
        if selection["emergency"] and raw.startswith("Provide starting system for ["):
            raw = re.sub(r"\[(standby engine generator sets used in emergency applications [^\]]+)\]"
                         r"\s*\[engine generator sets used in non-emergency applications [^\]]+\]", r"\1", raw)
            raw = re.sub(r"(?<=\d)and\b", " and", raw)
    if selection["diesel"] and raw.startswith("Engine burning diesel fuel conforming to "):
        fuel = re.search(r"\[(ASTM D975, Grade 2-D),?\]", raw)
        if not fuel or " at an ambient temperature" not in raw:
            raise ValueError("Review engine fuel alternatives")
        raw = raw.split("[", 1)[0] + fuel[1] + raw[raw.index(" at an ambient temperature"):]
    if selection["integral"]:
        if raw.startswith(("Float Switches for Day Tanks:", "Manually fill the day tank",
                           "Manually drain off fuel slowly from the day tank")):
            return ""
        raw = re.sub(r"\bfuel day tanks, ", "", raw, flags=re.I)
        if raw.startswith("Control Panel for All Tanks:"):
            raw = raw.replace("for each day tank", "for each integral tank")
        if raw.startswith("Each local fuel fill port on the day tank "):
            raw = raw.replace("the day tank", "the integral tank")
        if raw.startswith("Each tank must have capacity ") and "100 percent rated load" in raw:
            raw = re.sub(r"capacity .*? at 100 percent rated load", "capacity to supply fuel for " +
                         selection["hours"] + " hours at 100 percent rated load", raw)
        if raw.startswith("All Tanks: UL 142."):
            raw = re.sub(r"\[integral in skid\] \[free standing\]", "integral in skid", raw)
            raw = re.sub(r"\[minimum capacity of \[_+\] hours ([^\]]+)\] \[capacity as indicated\]",
                         r"minimum capacity of " + selection["hours"] + r" hours \1", raw)
    if selection["nonparallel"]:
        raw = re.sub(r"sequential starting; paralleling, and load-sharing for multiple engine-generator sets; ", "", raw)
        raw = raw.replace("without load, loading and unloading of each set, and synchronization of each set "
                          "with an energized bus.", "without load and for loading and unloading of each set.")
        raw = re.sub(r"Reactive droop compensation [^.]+\bduring parallel operation\. ?", "", raw)
    return raw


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
    generator = options.get("generator")
    if generator and "ENGINE-GENERATOR SET" not in title:
        raise ValueError("Check section for generator selections")
    omit_headings = set()
    if generator:
        if generator["starter"]:
            omit_headings.add("pneumatic")
            excluded = [*excluded, "air starting system"]
        if generator["nonparallel"]:
            omit_headings.update(("parallel operation", "load sharing", "synchronizing panel", "parallel operation test",
                                  "parallel operation test (commercial source)",
                                  "automatic paralleling and loading of engine-generator sets"))
            headings = {_clean("".join(t.itertext())).lower() for t in doc.iter("TTL")}
            if "automatic operation tests for stand-alone operation" in headings:
                omit_headings.add("automatic operation tests")
        if generator["duty"] == "standby":
            omit_headings.update(("prime rated sets", "capacity, prime"))
        if generator["integral"]:
            omit_headings.update(("day tank", "fuel transfer pumps"))
            excluded = [*excluded, "day tank"]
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
                if generator and len(cells) == 2 and cells[0] in generator["schedule"]:
                    cells[1] = generator["schedule"][cells[0]]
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
        if generator and node.tag in ("TXT", "OLI"):
            raw = _generator_text(raw, generator)
            if not raw:
                return []
        if node.tag == "ITM":
            raw = re.sub(r";\s*G\b(?:\s*,\s*(?:\[[_ ]+\]|[A-Z0-9]{1,3}\b))?", "; G", raw)
        result = []
        for block in raw.splitlines():
            if generator and generator["duty"] == "standby" and re.search(
                    r"prime applications only|^For prime rated units,", block, re.I):
                continue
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
        omitted_level = None
        for child in blocks(node):
            if omitted_level is not None:
                if child.tag == "OLI" and int(child.get("LEVEL", "1")) > omitted_level:
                    continue
                omitted_level = None
            if child.tag == "SPT":
                heading = child.find("TTL")
                if heading is None:
                    raise ValueError("Missing article heading")
                sub = lines(heading)
                if not sub or sub[0].lower() in omit_headings:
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
                    if child.tag == "OLI":
                        omitted_level = int(child.get("LEVEL", "1"))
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
    if generator:
        choices = re.findall(r"\bISO 8528 [^.\n]*?class (G\d+)\b", "\n".join(output), re.I)
        if len(choices) < 2 or {v.upper() for v in choices} != {generator["rating"]}:
            raise ValueError("Review generator class in guide and project requirements")
    return output + ["-- End of Section --"]


def render(data: bytes, number: str, title: str, options: dict) -> list[str]:
    """Return plain paragraphs from a single SEC guide and project selection."""
    try:
        return _render(data, number, title, options)
    except (ET.ParseError, LookupError, AttributeError, TypeError, UnicodeError) as exc:
        raise ValueError("Invalid SEC input or project options") from exc
