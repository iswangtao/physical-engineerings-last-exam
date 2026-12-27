def read_tables(root):
    """Read issued lateral-scope tables, LRFD. Steel entries are estimates for screening."""
    import hashlib, io, math, os, re, stat, subprocess, zipfile
    from fractions import Fraction
    from pathlib import Path
    from xml.etree import ElementTree as ET

    def require(ok, label):
        if not ok:
            raise ValueError(label)

    def one(items, label):
        rows = list(items)
        require(len(rows) == 1, 'missing or ambiguous ' + label)
        return rows[0]

    def find(pattern, text):
        return one(re.findall(pattern, text), pattern[:55])

    def pos(s):
        x = float(s)
        require(math.isfinite(x) and x > 0, 'expected a positive quantity')
        return x

    def add(data, key, value):
        require(key and key not in data, 'empty or duplicate mark ' + key)
        data[key] = value

    sources = {}
    project = Path(root) / 'project'
    require(project.is_dir() and not project.is_symlink(), 'expected project directory')

    def read(pattern):
        f = one(project.glob(pattern), pattern)
        require(not any((project / p).is_symlink() for p in f.relative_to(project).parents), 'linked directory')
        with os.fdopen(os.open(f, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as fp:
            s = os.fstat(fp.fileno())
            require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and 0 < s.st_size <= 8 << 20,
                    'unsupported source file')
            data = fp.read(s.st_size + 1)
            require(len(data) == s.st_size, 'changed source')
        add(sources, f.name, hashlib.sha256(data).hexdigest())
        return data

    def pdf(pattern):
        data = read(pattern)
        try:
            text = subprocess.check_output(['pdftotext', '-layout', '-enc', 'UTF-8', '-', '-'],
                                           input=data, stderr=subprocess.DEVNULL, timeout=8).decode()
        except (OSError, subprocess.SubprocessError, UnicodeError):
            text = ''
        if not text.strip():
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz
            with fitz.open(stream=data, filetype='pdf') as doc:
                text = ' '.join(p.get_text('text') for p in doc)
        return ' '.join(text.replace('−', '-').replace('ϕ', 'φ').replace('\xad', '').split())

    # Single-sheet constant data. Read by column letter, preserving blank columns.
    def sheet(pattern, title, header):
        with zipfile.ZipFile(io.BytesIO(read(pattern))) as z:
            def xml(path):
                require(z.getinfo(path).file_size <= 2 << 20, 'large sheet')
                return ET.fromstring(z.read(path))
            t = one(xml('xl/workbook.xml').iterfind('.//{*}sheet'), 'worksheet')
            require(t.get('name') == title, title)
            strings = []
            if 'xl/sharedStrings.xml' in z.namelist():
                strings = [''.join(s.itertext()) for s in xml('xl/sharedStrings.xml')]
            rows = []
            for row in xml('xl/worksheets/sheet1.xml').iterfind('.//{*}row'):
                cells = [''] * len(header)
                for c in row.findall('{*}c'):
                    key = c.get('r', '')
                    require(re.fullmatch('[A-Z][0-9]+', key) and c.find('{*}f') is None, 'nonliteral row')
                    idx = ord(key[0]) - ord('A')
                    kind = c.get('t', 'n')
                    require(idx < len(cells) and kind in ('inlineStr', 'n', 's'), key)
                    val = ''.join(c.itertext()).strip()
                    cells[idx] = strings[int(val)] if kind == 's' else val
                if any(cells):
                    rows.append(cells)
            i = one((i for i, row in enumerate(rows) if row == header), title + ' columns')
            return rows[i + 1:]

    prices = sheet('*_procurement/PROC-*.xlsx', 'RATES', ['ITEM', 'MARK', 'DESCRIPTION', 'UNIT', 'RATE (USD)'])
    cap = pos(one((r[4] for r in prices if r[0] == 'CAPITAL CAP FOR THE LATERAL SCOPE (USD)'), 'cap'))
    basis = one((r[1] for r in prices if r[0] == 'Quantity basis:'), 'pricing units')
    scope = one((r[1] for r in prices if r[0] == 'Scope covered by the cap:'), 'cost scope')
    rates, units, desc, groups = {}, {}, {}, {}
    for item, mark, description, unit, rate in prices:
        if not unit and not description:
            continue
        add(rates, mark, pos(rate))
        units[mark], desc[mark] = unit, description
        groups.setdefault(item, []).append(mark)

    def marks(item, unit):
        keys = groups.get(item, [])
        require(keys and all(units[k] == unit for k in keys), item + ' unit')
        return keys

    # Match complete vendor rows against the corresponding procurement descriptions.
    deck, joints, bases, anchors = {}, {}, {}, {}
    bds = pdf('*_vendor/BDS*.pdf')
    rpc = pdf('*_vendor/RPC*.pdf')
    require("Sn (plf)" in bds and "G' (kip/in)" in bds and 'k (kip/in)' in rpc
            and 'Vn (kip)' in rpc and rpc.count('Tn (kip)') == 2, 'vendor units')
    phi = pos(find(r'load and resistance factor design use φ = ([\d.]+)', bds))
    phi_j = pos(find(r'Use φ = ([\d.]+) for shear on embedded connectors in LRFD', rpc))
    phi_t = pos(find(r'Use φ = ([\d.]+) in LRFD .*?for both base tie-downs and wall anchorage', rpc))
    require(max(phi, phi_j, phi_t) <= 1, 'LRFD resistance factors')
    for k in marks('deck attachment', 'per sq ft of roof'):
        fastening, sidelap = desc[k].split(', sidelap ')
        pattern = re.escape(k + ' ' + fastening + ' ' + sidelap)
        sn, g = map(pos, find(pattern + r' ([\d.]+) ([\d.]+)\b', bds))
        deck[k] = dict(sn_plf=sn, g_kip_in=g, capacity_plf=phi * sn)
    for k in marks('panel joint connector', 'each'):
        vn, stiffness, q = find(re.escape(k + ' ' + desc[k]) +
                                r' *([\d.]+) ([\d.]+) (intermediate|special) precast', rpc)
        joints[k] = dict(vn_kip=pos(vn), k_kip_in=pos(stiffness), capacity_kip=phi_j * pos(vn),
                         qualification=q + '_precast')
    for dest, item, unit in [(bases, 'panel base tie-down', 'each panel'),
                             (anchors, 'wall-to-diaphragm anchor', 'each')]:
        for k in marks(item, unit):
            tn = pos(find(re.escape(k + ' ' + desc[k]) + r' ([\d.]+)\b', rpc))
            dest[k] = dict(tn_kip=tn, capacity_kip=phi_t * tn)
    spacing = find(r'available spacings on this project are ((?:[\d.]+ ft, )*[\d.]+ ft)\.', rpc)
    spacing_ft = [pos(s) for s in re.findall(r'([\d.]+) ft', spacing)]
    start, end = map(int, find(r'joint may carry (\d+) to (\d+) connectors', rpc))
    require(0 < start <= end <= 100, 'connector count')
    joint_counts = list(range(start, end + 1))

    # PROC supplies section names and prices. DAP supplies E but no grade or strength.
    dap = pdf('*_seismic/DAP*.pdf')
    e = pos(find(r"member's area and E = ([\d,]+) ksi", dap).replace(',', ''))
    steel = {}
    for k in marks('chord / collector / drag strut', 'per lin ft'):
        shape = desc[k].split()[0]
        if re.fullmatch(r'L[\d.]+x[\d.]+x[\d./]+', shape):
            a, b, t = (float(Fraction(x)) for x in shape[1:].split('x'))
            require(0 < t < min(a, b), 'angle size')
            area = (a + b - t) * t
            method = '(a+b-t)*t, sharp-corner approximation, in'
        elif re.fullmatch(r'W[\d.]+x[\d.]+', shape):
            area = pos(shape.split('x')[1]) * 144 / 490
            method = '144*nominal lb per ft / assumed 490 lb per cubic ft'
        else:
            raise ValueError('unsupported section ' + shape)
        steel[k] = dict(shape=shape, area_in2=area, estimated=True, area_basis=method, e_ksi=e,
                        grade=None, assumed_fy_ksi=36, assumed_phi=0.9, capacity_kip=0.9 * 36 * area)
    premium = marks('SFRS detailing premium', 'each panel')
    require(len(rates) == sum(map(len, (deck, joints, bases, anchors, steel, premium))), 'unpriced scope')

    rtu = {}
    rows = sheet('*_drawings/M-*.xlsx', 'RTU SCHEDULE',
                 ['TAG', 'SERVICE', 'X (ft)', 'Y (ft)', 'OPERATING WEIGHT (lb)', 'PHASE', 'NOTE'])
    for tag, service, x, y, weight, phase, note in rows:
        if not tag:
            continue
        require(phase in ('1', '2') and math.isfinite(float(x)) and math.isfinite(float(y)), 'RTU data')
        add(rtu, tag, dict(x_ft=float(x), y_ft=float(y), weight_lb=pos(weight), phase=int(phase)))
    total = pos(one((r[4] for r in rows if r[1] == 'PHASE 1 TOTAL OPERATING WEIGHT (lb)'), 'phase 1'))
    require(sum(v['weight_lb'] for v in rtu.values() if v['phase'] == 1) == total, 'phase 1 total')
    raw = read('*_drawings/architectural/A-*.dxf').decode('utf-8-sig').splitlines()
    require(len(raw) % 2 == 0, 'DXF record pairs')
    kind = layer = ''
    notes = []
    for code, value in zip(raw[::2], raw[1::2]):
        if code.strip() == '0':
            kind, layer = value.strip(), ''
        elif code.strip() == '8':
            layer = value.strip()
        elif code.strip() == '1' and kind == 'TEXT' and layer == 'NOTE':
            notes.append(value.strip())
    roof = pos(find(r'ROOF DEAD LOAD [^\n]*?= ([\d.]+) PSF', '\n'.join(notes)))
    wall = pos(find(r'EXTERIOR WALLS [^\n]*?PANELS, ([\d.]+) PSF', '\n'.join(notes)))

    sdc = pdf('*_seismic/SDC*.pdf')
    cases = {}
    block = find(r'CASE DIRECTION ACCIDENTAL ECCENTRICITY MASS CASE ORTHOGONAL STAGE (.*?) The .future. mass case', sdc)
    fields = block.split()
    require(fields and len(fields) % 6 == 0 and 'may work in LRFD' in sdc, 'load case layout or format')
    for i in range(0, len(fields), 6):
        key, direction, sign, mass, combo, stage = fields[i:i+6]
        require(direction in ('X', 'Y') and sign in ('+1', '-1') and combo in ('-', '100/30')
                and (mass, stage) in [('base', 'final'), ('future', 'final'), ('erection', 'erection')], key)
        add(cases, key, dict(direction=direction, sign=int(sign), mass=mass,
                             orthogonal=0 if combo == '-' else int(combo.split('/')[1])/100, stage=stage))
    tmp = pdf('*_procurement/ERC*.pdf')
    side, x = find(r'deck (east|west) of grid line X = ([\d.]+) ft is not yet fastened', tmp)
    erc = dict(factor=pos(find(r'construction-stage seismic load is taken as ([\d.]+) times', tmp)),
               x_ft=float(x), side=side, brace_kip=pos(find(r'Minimum brace capacity, each ([\d.]+) kip', tmp)),
               spacing_ft=pos(find(r'Maximum brace spacing along the wall ([\d.]+) ft', tmp)),
               removal=find(r'Braces removed (only after [^.]*? bay)', tmp),
               cases=list(find(r'Cases (\w+) and (\w+) of SDC-', tmp)))
    require(set(erc['cases']) == {k for k, c in cases.items() if c['stage'] == 'erection'}
            and 0 < erc['factor'] < 1, 'ERC and SDC stage mismatch')
    return dict(format='LRFD', rates=rates, units=units, descriptions=desc, cap_usd=cap, scope=scope,
                quantity_basis=basis, deck=deck, joints=joints, bases=bases, anchors=anchors, steel=steel,
                steel_limit='Assumed gross tensile yield only. Confirm grade, properties, buckling, '
                            'net section, bracing and connections before relying on these estimates.',
                resistance_factors=dict(deck=phi, joint=phi_j, base_anchor=phi_t),
                spacing_ft=spacing_ft, joint_counts=joint_counts, roof_psf=roof, wall_psf=wall,
                rtu=rtu, cases=cases, erc=erc, sources=sources)
