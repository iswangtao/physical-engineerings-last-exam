def study(files, loads, allowance):
    """Read IFC power plans, riser schedule, duct sections and code notes."""
    import math
    import re

    def require(test, label):
        if not test:
            raise ValueError("Drawing check: " + label)

    def entities(raw):
        lines = raw.decode("utf-8-sig").splitlines()
        require(len(lines) % 2 == 0, "DXF group pairs")
        tags = [(int(k), v.strip()) for k, v in zip(lines[::2], lines[1::2])]
        i = tags.index((2, "ENTITIES"))
        require(tags[i - 1] == (0, "SECTION"), "ENTITIES section")
        row = {}
        for key, value in tags[i + 1:]:
            if key == 0:
                if row and row.get(67, ["0"])[0] == "0":
                    yield row
                if value == "ENDSEC":
                    return
                row = {}
            row.setdefault(key, []).append(value)
        raise ValueError("Unclosed DXF section")

    def one(pattern, lines):
        values = [m for line in lines if (m := re.search(pattern, line))]
        require(len(values) == 1, pattern)
        return values[0]

    def duct_bank(block, sheet):
        nom, spec = one(r" ([\d.]+) IN (\S+) DUCT,", block[:1]).groups()
        cover = float(one(r"COVER TO TOP OF ENCASEMENT ([\d.]+) IN", block)[1])
        w, h = map(float, one(r"ENCASEMENT ([\d.]+) IN WIDE X ([\d.]+) IN DEEP", block).groups())
        sx, sy = map(float, one(r"DUCT SPACING ([\d.]+) IN HORIZONTAL, ([\d.]+) IN VERTICAL", block).groups())
        size, duct, inside, outside = one(
            r"^DUCT ([\d.]+) IN (\S+): ([\d.]+) IN INSIDE, ([\d.]+) IN OUTSIDE DIAMETER", block).groups()
        di, do = float(inside), float(outside)
        require(float(nom) == float(size) and spec == duct and
                0 < di < do < min(sx, sy) and cover >= 0, "duct details")
        positions, reserved, available, notes = {}, [], [], {}
        for line in block:
            if m := re.match(r"^(\S+): (.*NOT AVAILABLE.*)", line):
                notes[m[1]] = m[2]
            if m := re.fullmatch(r"(\S+) X ([\d.]+) DEPTH ([\d.]+) (\w+)", line):
                tag, x, y, status = m.groups()
                x, y = float(x), float(y)
                require(status in ("RESERVED", "AVAILABLE") and tag not in positions and
                        do / 2 <= min(x, w - x, y - cover, cover + h - y) and
                        all(math.dist((x, y), p) >= do for p in positions.values()), "duct " + tag)
                positions[tag] = [x, y]
                (reserved if status == "RESERVED" else available).append(tag)
        require(available and set(notes) <= set(reserved), "duct reservation")
        return dict(sheet=sheet, units="in", trade=float(nom), spec=spec, id=di, od=do, cover=cover,
                    width=w, height=h, spacing=[sx, sy], center_depth=cover + h / 2, positions=positions,
                    available=available, reserved=reserved, notes=notes, circuits=[])

    allowance = float(allowance)
    require(math.isfinite(allowance) and allowance >= 0, "end allowance")
    plans, installations = {}, {}
    for row in loads:
        key = str(row[0]).strip()
        require(key and key not in plans and len(row) >= 12, "load " + key)
        plans[key] = str(row[11]).strip()
        installations[key] = str(row[10]).strip()
    routes, rises, banks, drawings = {}, {}, {}, {}
    code_sheet = riser_sheet = None
    for path in sorted(files):
        if not path.lower().endswith(".dxf") or "superseded" in path.lower():
            continue
        rows = list(entities(files[path]))
        texts = sorted([(float(e[20][0]), float(e[10][0]), " ".join(e[1][0].upper().split()))
                        for e in rows if e[0][0] == "TEXT"], key=lambda t: (-t[0], t[1]))
        lines = [v for y, x, v in texts]
        if not any("ISSUED FOR CONSTRUCTION" in t for t in lines):
            continue
        stamp = one(r"^SHEET (\S+) PROJECT .+ ISSUED FOR CONSTRUCTION .+", lines)
        sheet = stamp[1]
        require(sheet not in drawings, "duplicate sheet " + sheet)
        drawings[sheet] = path
        if sheet in plans.values():
            require("COORDINATES IN FEET" in stamp[0], "plan units " + sheet)
            prefix = one(r"LAYER (\S+)<CIRCUIT>", lines)[1]
            riser = one(r"SEE RISER DIAGRAM ([\w-]+)", lines)[1]
            for e in rows:
                layer = e.get(8, [""])[0]
                if not layer.startswith(prefix):
                    continue
                key = layer[len(prefix):]
                require(plans.get(key) == sheet and key not in routes, "route " + key)
                require(e[0][0] == "LWPOLYLINE" and not int(e.get(70, ["0"])[0]) & 1
                        and not any(map(float, e.get(42, []))), "non-linear or closed " + key)
                points = [[float(x), float(y)] for x, y in zip(e[10], e[20])]
                require(len(points) == len(e[10]) == len(e[20]) == int(e[90][0]) >= 2,
                        "vertices " + key)
                routes[key] = dict(sheet=sheet, layer=layer, vertices=points, riser=riser)
        if any("VERTICAL RUN SCHEDULE" in t for t in lines):
            require(riser_sheet is None and "COORDINATES IN FEET" in stamp[0], "riser")
            riser_sheet = sheet
            for t in lines:
                if m := re.fullmatch(r"(\S+) RISE ([\d.]+)'", t):
                    require(m[1] not in rises, "duplicate rise " + m[1])
                    rises[m[1]] = float(m[2])
        if any("DUCT POSITION TABLE -" in t for t in lines):
            require("SECTIONS IN INCHES" in stamp[0], "duct dimensions")
            cuts = [j for j, t in enumerate(lines) if t.startswith("SECTION - DUCT BANK ")]
            circles = sum(e.get(8) == ["E-DUCT"] and e[0][0] == "CIRCLE" for e in rows)
            for i, j in zip(cuts, cuts[1:] + [len(lines)]):
                block = lines[i:j]
                name = re.match(r"SECTION - DUCT BANK (\S+)", block[0])[1]
                require(name not in banks and "DUCT POSITION TABLE - " + name + " (INCHES)" in block,
                        "position table " + name)
                banks[name] = duct_bank(block, sheet)
                circles -= len(banks[name]["positions"])
            require(circles == 0 and cuts, "duct count")
        if any("CODES OF RECORD -" in t for t in lines):
            require(code_sheet is None, "duplicate code sheet")
            code_sheet, code_lines = sheet, lines
            nfpa = int(one(r"NFPA 70 .*?(\d{4}) EDITION", lines)[1])
            ibc = int(one(r"\(IBC\), (\d{4}) EDITION", lines)[1])
            adopted = one(r"^\d+\. (.+?) - THE ADOPTING DOCUMENT", lines)[1]
            precedence = one(r"ORDER OF PRECEDENCE: (.+)", lines)[1]
            record = dict(nfpa70_edition=nfpa, ibc_edition=ibc, adopted_by=adopted, precedence=precedence)
    require(code_sheet and plans and routes.keys() == plans.keys() == rises.keys(), "codes or route coverage")
    segments, lengths = {}, {}
    for key, sheet in plans.items():
        route = routes[key]
        require(riser_sheet == route["riser"], "riser reference " + key)
        p = route["vertices"]
        legs = [math.dist(a, b) for a, b in zip(p, p[1:])]
        horizontal = math.fsum(legs)
        require(math.isfinite(horizontal) and horizontal > 0 and math.isfinite(rises[key]), "run " + key)
        segments[key] = [horizontal, rises[key]]
        lengths[key] = math.ceil(math.fsum(legs + [rises[key], 2 * allowance]))
        if m := re.search(r"\bduct[- ]bank\s+(\S+)", installations[key], re.I):
            bank = m[1].upper()
            require(bank in banks, "installation " + key)
            banks[bank]["circuits"].append(key)
            route["bank"] = bank
    return dict(lengths=lengths, segments=segments, routes=routes, banks=banks, drawings=drawings,
                codes_of_record=record, codes=dict(record, NEC=nfpa, IBC=ibc),
                code_lines=code_lines, code_sheet=code_sheet, riser_sheet=riser_sheet,
                allowance_per_end_ft=allowance)
