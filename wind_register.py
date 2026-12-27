def register(root,model):
    """Issued wind package only. Return the six Register columns, without a header."""
    import re,zipfile,openpyxl
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    from pathlib import Path
    import xml.etree.ElementTree as ET

    project=Path(root)/'project'
    result=[]
    def clean(s):
        return ' '.join(s.split())
    def put(doc,key,what,value,unit,items):
        row=[doc,key,what,value,unit,items]
        if not all(str(v).strip() for v in row) or len(re.findall(r'\d+(?:\.\d+)?',' '.join(map(str,row))))>8:
            raise ValueError(row)
        result.append(row)

    def pdf(f):
        with fitz.open(f) as file:
            return '\n'.join(p.get_text() for p in file)
    def one(prefix):
        files=[x for x in project.glob('*/*') if x.name.startswith(prefix)
               and 'archive' not in x.parent.name.lower() and x.suffix in ('.pdf','.docx','.xlsx')
               and 'superseded' not in x.name.lower()]
        if len(files)!=1 or not files[0].resolve().is_relative_to(project.resolve()):
            raise ValueError('check current issue '+prefix)
        return files[0]
    issued=pdf(one('T-'))
    def read(prefix):
        if prefix.startswith('!'):
            f,=project.glob('10*/*/'+prefix[1:]+'_*.dxf')
            if not f.resolve().is_relative_to(project.resolve()):
                raise ValueError('drawing path')
            doc=f.stem.split('_')[0]
            raw=f.read_text()
            rev=re.search(r'SHEET +'+doc+r' +REV +(\w+)',raw)[1]
            if not re.search(r'(?:Note )?\d+[\n ]'+doc+r' [^\n]+\n'+rev+r'\n[\d-]+\nissued\b',issued):
                raise ValueError('check issued drawing '+doc)
            return doc,{'Note '+k:v for k,v in re.findall(r'(?m)^(?:NOTE )?(\d+)[:.] +([A-Z].*)',raw)}
        f=one(prefix)
        doc=f.stem.split('_')[0]
        if f.suffix=='.xlsx':
            wb=openpyxl.load_workbook(f,read_only=True,data_only=True)
            try:
                notes={k:clean(v) for k,v in wb['Notes'].values if k.startswith('Note ')}
                for sheet in wb:
                    if sheet.title.startswith('Table '):
                        tag=' '.join(sheet.title.split()[:2])
                        notes[tag]=' '.join(next(sheet.values))
                    if sheet.title=='Framing':
                        h,*rows=sheet.values
                        for r in rows:
                            put(doc,'Framing','Axial chord area',r[h.index('chord_area_in2')],'in²',r[0])
                return doc,notes
            finally:
                wb.close()
        if f.suffix=='.docx':
            with zipfile.ZipFile(f) as z:
                xml=ET.fromstring(z.read('word/document.xml'))
                text='\n'.join(''.join(x.itertext()) for x in xml.findall('.//{*}p'))
        else:
            text=pdf(f)
        if prefix=='Spec':
            doc='Spec '+re.search(r'Section ([0-9 ]+) - Submittal',text)[1]
        elif doc not in text:
            raise ValueError('check document identity '+doc)
        if prefix in ('WT-','TS-','SR-','EOR-'):
            m=re.search(r'Note \d+\s+'+re.escape(doc)+r' [^\n]+\n(\w+)\n[\d-]+\nissued\b',issued)
            if not m or (prefix=='EOR-' and 'Revision '+m[1]+',' not in text):
                raise ValueError('check transmittal '+doc)
        parts=re.split(r'(?m)^(\d{1,2}(?:\.\d{1,2})*)\.? +(?=[A-Z])',text)
        return doc,{k:clean(v) for k,v in zip(parts[1::2],parts[2::2])}
    rules=r"""
@EOR-
2|Referenced load standard|ASCE/SEI [\d-]+||Wind loads
3.1|Initial pressure basis|strength level||Pressure patches
3.2|Gravity contribution|dead load enters only the panel stability check||Diaphragm
3.3|Report ASD wind effects|load combination ([\d.]+W)||Plans and schedules
4.1|Enclosure classification|classification: (\w+)||Building envelope
4.1|Internal coefficient|GCpi = (±\d+\.\d+)||Enclosed building
4.1|Internal pressure|cancels in the net lateral force||Diaphragm
4.2|Velocity pressure constant|q\(z\) = ([\d.]+)|psf per mph squared|All heights
4.2|Exposure profile|Kz\(z\) = ([^\n]+?), z not||Velocity pressure
4.2|Minimum elevation|not taken less than ([\d.]+) ft|ft|Velocity pressure
4.2|Directionality factor|Kd = ([\d.]+)||Velocity pressure
4.3|Topographic coverage|applies over the whole footprint||Wind loads
4.4|Altitude adjustment|Ke = (exp\([^)]+\))||Velocity pressure
4.5|Scenario identifiers|The (\w+) scenarios|cases|All schedules
5.1|Panel joints|transfer no in-plane shear||Pier reactions
5.2|Concrete strength|f'c = ([\d.]+) psi|psi|Panels
5.2|Elastic modulus|Ec = ([\d.]+) ksi|ksi|Panels
5.2|Shear modulus ratio|G = ([\d.]+) Ec|fraction|Panels
5.2|Concrete unit weight|unit weight ([\d.]+) pcf|pcf|Panel stability
5.3|Resolve shop drawing differences|the as-built model governs||Pier geometry
5.4|Minimum active strip width|leg narrower than ([\d.]+) ft|ft|Piers
5.5|Pier boundary|cantilever pier fixed at the foundation and free at the roof deck||Pier springs
5.5|Combined pier stiffness|k = (1 / .*?) \[kip/in\]|kip/in|Pier springs
5.5|Parapet stiffness|contributes no in-plane stiffness||Piers
5.6|Panel reaction|sum of the shears of its legs||Panels
5.7|Base shear capacity|per foot of panel length||Base connections
5.8|Stability combination|ASD combination ([\d.]+D \+ [\d.]+W)||Panel stability
5.8|Self weight|GROSS panel area||Panel stability
5.8|Resisting arm|half the panel length||Self weight
5.8|Tie lever arm|lever arm equal to the panel length||Tie-downs
6.1|Wall patch pressure|p = (q_h \* Cp)|psf|Facades
6.1|Parapet patch pressure|p = (q_p \* GCpn)|psf|Parapets
6.2|Patch plan extent|full length of the panel||Pressure patches
6.3|Loaded area|gross wall area||Doors and louvers
6.4|Roof transfer|R_roof = (p \* A \* z / h)|lb|Roof line loads
6.4|Foundation transfer|R_base = (p \* A \* \(1 - z/h\))|lb|Base reactions
6.5|Line load direction|inward normal||Wall lines
6.6|Torsional load multiplier|factored by ([\d.]+)||Principal axes
6.6|Accidental eccentricity|e = \+/- ([\d.]+)|fraction of width|Torsional cases
6.6|Plan moment|M_T = (e \* B \* \x7cF\x7c)||Diaphragm
6.6|Rotational loading|perpendicular to that radius||Tributary nodes
7.1|Uniform deck assignment|Exactly (\w+) deck type|type per zone|Deck zones
7.2|Unit shear limit|ASD shear capacity||Every zone
7.3|Span adjustment|stiffness only, never to strength||Deck zones
8.2|Peak relative deflection|must not exceed ([\d.]+) in|in|Each direction and case
8.2|Deflection reference|stiffness-weighted mean displacement||Resisting piers
8.3|Pier drift limit|must not exceed (h / \d+)||Pier tops
9|Required semi-rigid analysis|DIAPH-MT [\d.]+||Diaphragm
9.1|Mesh inclusion|centre lies inside the roof outline and outside a roof opening||Membrane
9.1|Initial mesh|Refinement levels: L\d H = ([\d.]+) ft|ft|Convergence
9.1|Reporting mesh size|, L\d H = ([\d.]+) ft,|ft|Convergence
9.1|Fine mesh|, L\d H = ([\d.]+) ft\.|ft|Convergence
9.2|Membrane integration|(\d+ x \d+) Gauss||Bilinear cells
9.2|Shear rigidity|Ghat = (\d+ \* G')|kip/ft|Membrane
9.2|Framing modulus|Es = ([\d,]+) ksi|ksi|Smeared axial rigidity
9.2|Deck axial contribution|not credited with axial rigidity||Membrane
9.3|Member modulus|Es = ([\d,]+) ksi|ksi|Chord and collector bars
9.3|Bar discretisation|one bar per mesh interval||Member lines
9.4|Spring position|nearest the mid-point of the leg||Supports
9.4|Coincident springs|stiffnesses add||Supports
9.5|Nodal loads|piecewise-linear hat functions||Wall perimeter
9.6|Element recovery|engineering shear strain at the element centre||Unit shear
9.6|Station recovery|centre is nearest the station||Wall edge element
9.6|Wall reaction|sum of its piers' spring forces||Shear walls
9.6|Bar envelope|largest bar force on that line||Chords and collectors
9.7|West reaction convergence|must not exceed ([\d.]+) %|%|Wind check
9.7|Convergence quantity|reaction of wall line (\w+ under scenario \w+)||Successive meshes
9.7|Reporting mesh|Level (\w+) is the level||All schedules
9.8|Procedure verification|Verification example ([\w-]+)||Membrane
10.1|Member coverage|over its full length||Every line
10.2|Member checks|tension and compression||Chords
10.3|Opening collector path|around the mechanical well||Collectors
11.1|Page format|package on (.*? sheets, portrait)||Calculations
11.2|Roof plan views|transverse and the longitudinal direction||Drawings
11.2.1|Report stations|fractions ([\d., ]+) of the line|fraction|All lines and cases
11.3|Relative tolerance|within ([\d.]+) %|%|Schedules
11.3|Shear absolute tolerance|or ([\d.]+) plf|plf|Schedules
11.3|Force absolute tolerance|/ ([\d.]+) kips|kip|Schedules
11.3|Displacement tolerance|/ ([\d.]+) in|in|Schedules
@NDDC-AHJ-
1|Adopted code|\d+ International Building Code||Design basis
2|Risk category|Risk Category ([IV]+)||Design basis
2|Basic wind speed|Basic wind speed V ([\d.]+) mph|mph|Wind loads
2|Exposure|Exposure Category ([A-Z])||Terrain
2|Wind directionality|Kd ([\d.]+)||Pressure
3|Required model|semi-rigid diaphragm analysis||Roof
@TS-
4|Topographic factor|Kzt = ([\d.]+)\.||All azimuths
@ALTA-
1|Site benchmark|Site benchmark ([\w-]+)||Site ground
@SR-
3|Deck bearing|deck bearing is ([\d.]+) ft|ft|Pier height
4|Typical top|top of panel is ([\d.]+) ft|ft|Parapets
5.2|Screen top|top of panel is ([\d.]+) ft|ft|North wall
5.2|Screen range|Between (x = .*?) on the north|ft|North wall
5.3|Screen solidity|solid precast over its full height||Screen pressure
@WT-
3|Facade reference|q_h \* Cp||Wall pressure
4|Direction convention|clockwise from north||Incoming wind
6.1|Positive pressure|toward the surface||Facades
6.2|Corner suction|amplification is in the reported coefficients||Notch
6.3|Net pressure|q_p \* GCpn||Both parapet faces
6.4|Internal pressure|not part of this study||Pressure data
@KRS-CN
2.1|Embed allowable shear|shear of ([\d.]+) kips|kip|Each embed
2.3|Maximum embed spacing|not more than (\d+) ft|ft|Panel
2.3|Minimum embeds|minimum of (\w+) per panel|each|Panel
2.3|Shear or spacing|larger of.*?roof-level shear||Embed count
2.4|Embed rate|\$([\d,]+) per embed|USD/each|Cost
3.1|Base shear allowance|shear of ([\d.]+) kips per foot|kip/ft|Panel length
3.2|Overloaded base|requires a panel redesign||Panels
4.2|Tie uplift capacity|capacity of ([\d.]+) kips|kip|Each end
4.2|Tie quantity|one assembly per panel||Cost
4.3|Tie rate|\$([\d,]+) per panel|USD/panel|Cost
@OBD-
4.4|Relative deflection|supports of ([\d.]+) in|in|Each case and axis
4.6|Maximum deck types|not more than (\d+) distinct|types|Whole roof
4.7|Installed cost limit|capped at \$([\d,]+)|USD|Lateral package
4.7|Chord steel rate|\$([\d.]+) per pound|USD/lb|Steel
@CDS-
Table 3|Published deck properties|nominal_shear_strength_plf|plf|Deck zones
Note 2|ASD divisor|omega_d = ([\d.]+)\.||Nominal shear
Note 3|Rib direction|perpendicular to the supporting joists||Deck
Note 4|Reference span|tabulated for a deck span of (\d+) ft|ft|Stiffness
Note 4|Short span factor|by ([\d.]+)\. The adjustment||Deck stiffness
Note 5|Installed rate|per square foot of deck||Cost
@KRS-CH
Table 1|Section checks|allowable_tension_kips allowable_compression_kips|kip|Member lines
Note 1|Splices|full-strength splices||Member lines
Note 2|Allowables|already include the factor of safety||ASD forces
Note 3|Brace spacing|braced by the deck at (\d+) ft|ft|Compression
Note 4|Installed rate|\$([\d.]+) per pound|USD/lb|Member costs
@SJ-
Note 1|Typical joist spacing|north-south at (\d+) ft|ft|Joists
Note 1|Typical deck span|between joists at (\d+) ft|ft|G prime
Note 2|Adjusted deck span|deck span there is (\d+) ft|ft|Mechanical bay
Note 2|Doubled joist spacing|doubled to (\d+) ft|ft|Mechanical bay
Note 3|Girder spacing|column lines at (\d+) ft|ft|Girder stiffness
@Spec
1.2|Distributed loads|pounds per linear foot||Shear and line load
1.3|Coordinate origin|south-west building corner||Grid
1.5|Worksheet headings|first row||Schedules
1.6|Design basis format|Markdown||Narrative
1.6|Load case table|governing wind scenario for each wall line||Narrative
1.7|View labels|TRANSVERSE and the LONGITUDINAL||Plans
1.7|Load annotation|loads shown are (ASD)||Plans
1.8|Register columns|document, clause, requirement, value, units, items||Register
@!A-101
Note 1|Roof perimeter|GENERATOR YARD NOTCH||Roof
Note 2|Opening geometry|FEDERATED MODEL||Panels
@!A-301
Note 2|Typical top|PANEL IS \+([\d.]+)'|ft|Outside screen
@!PC-S02
Note 4|Field cuts|VERIFY AGAINST THE .*? (FEDERATED MODEL)||Openings
Note 5|Panel coupling|NO IN-PLANE SHEAR||Joints
@!S-201
Note 1|Rib direction|RIBS (EAST-WEST)||Deck
Note 4|Zone assignments|ONE DECK TYPE PER ZONE||Roof
Note 5|Boundary chords|ON THE DIAPHRAGM BOUNDARY||Chord lines
Note 6|Collector destination|GENERATOR YARD WALLS||Notch
Note 7|Opening collectors|AROUND THE MECHANICAL WELL||Roof opening
Note 8|Partial zone|AREA IS LESS THAN THE GRID RECTANGLE||Notch
"""
    for line in rules.strip().splitlines():
        line=line.strip()
        if line.startswith('@'):
            doc,sections=read(line[1:])
            continue
        key,what,pattern,unit,items=line.split('|')
        source=sections.get(key,'')
        m=re.search(pattern,source)
        if not m:
            raise ValueError((doc,key,what,source[:170]))
        v=clean(m[1] if m.groups() else m[0])
        def cast(value):
            return float(value.replace(',','')) if re.fullmatch(r'[\d,]+(?:\.\d+)?',value) else value
        x=cast(v)
        if isinstance(x,float) and x.is_integer():
            x=int(x)
        check={'Basic wind speed':'speed_mph','Topographic factor':'Kzt','Deck bearing':'deck_ft',
               'Wind directionality':'Kd','Directionality factor':'Kd','Elastic modulus':'Ec_ksi',
               'Minimum active strip width':'min_ft','Site benchmark':'benchmark'}.get(what)
        if check and check in model and x!=model[check]:
            raise ValueError('verify '+check)
        if what=='Report stations' and [float(t) for t in v.split(',')]!=model.get('stations'):
            raise ValueError('verify station list')
        put(doc,key,what,x,unit or ('dimensionless' if isinstance(x,(float,int)) else 'text'),items)
        if what=='Site benchmark':
            z=cast(re.search(r'\b'+re.escape(v)+r' [\d.,]+ [\d.,]+ ([\d.,]+)',source)[1])
            if z!=model['zg_ft']:
                raise ValueError('verify survey height')
            put(doc,key,'Ground elevation',z,'ft',v)
    if len(result)>150:
        raise ValueError('review register size')
    return result
