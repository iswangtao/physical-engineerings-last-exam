def register(root, system=None):
    """Read the current LRFD design requirements and the selected bearing-wall row."""
    import csv, io, json, re, zipfile
    from pathlib import Path
    import xml.etree.ElementTree as ET
    from openpyxl import load_workbook
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz

    root = Path(root).resolve(strict=True)
    records = []
    def check(ok, msg):
        if not ok:
            raise ValueError('Review seismic source: ' + msg)
    def data(glob):
        files = [f for f in root.glob(glob) if 'SUPERSEDED' not in f.name and '90_archive' not in f.parts]
        check(len(files)==1, glob)
        f = files[0]
        check(f.resolve()==f and f.is_file() and f.stat().st_size < 8_000_000, glob)
        rel = f.relative_to(root)
        if trans and rel.parts[0]=='project' and (f.suffix in ('.xlsx','.pdf','.docx') or f.name.startswith('ERL-')):
            check(rel.as_posix()+' - ISSUED FOR DELEGATED DESIGN' in trans, 'issue status '+f.name)
        return f.read_bytes()
    def match(src, pattern):
        m = re.search(pattern, src, re.I)
        check(m, pattern)
        return m
    def get(src, pattern):
        return match(src, pattern)[1]
    def norm(src):
        return ' '.join(src.replace('\u00ad','').replace('−','-').split())
    def pdf(glob, pages=None):
        with fitz.open(stream=data(glob),filetype='pdf') as doc:
            if 'DAP-' in glob:
                spans = [s for page in doc for block in page.get_text('dict',flags=0)['blocks']
                         for line in block.get('lines',[]) for s in line['spans']]
                for i, span in enumerate(spans[:-1]):
                    a = re.search(r'multiplied by (\d+)$',span['text'].strip())
                    if a and spans[i+1]['flags'] & 1:
                        power = spans[i+1]['text'].strip()
                        check(power.isdigit(), 'rigid model exponent')
                        rigid.append(a[1]+'^'+power)
            return norm(' '.join(doc[n].get_text() for n in (pages if pages else range(len(doc)))))
    def book(glob, sheet):
        wb = load_workbook(io.BytesIO(data(glob)), read_only=True, data_only=True)
        try:
            return list(wb[sheet].values)
        finally:
            wb.close()
    def word(glob):
        with zipfile.ZipFile(io.BytesIO(data(glob))) as z:
            return norm(' '.join(ET.fromstring(z.read('word/document.xml')).itertext()))
    def text(glob):
        return data(glob).decode('utf-8-sig')
    def csvrows(glob):
        return csv.DictReader(io.StringIO(text(glob)))
    trans = None
    names = book('templates/constraint_register.xlsx', 'CONSTRAINT REGISTER')[0]
    check(names==('REQUIREMENT','DOCUMENT','CLAUSE','VALUE','ITEMS BOUND','HARD/SOFT'),'register template')
    template = json.loads(data('templates/design_record.json'))
    walls = ', '.join(template['wall_lines'])
    deck = 'diaphragm'
    both = walls + ', ' + deck
    def row(doc, clause, req, value, items=both, status='hard'):
        cells = [req,doc,str(clause),str(value),items,status]
        check(all(x and x[0] not in '=+@-' for x in cells), req)
        records.append(cells)

    trans = pdf('project/*_admin/T-*_Document*.pdf')
    check('archive are superseded' in trans, 'archive status')
    rigid = []
    def issue(doc):
        path = get(trans, r'(project/[\w/]+/'+re.escape(doc)+r'_[\w.-]+\.pdf) - ISSUED')
        source = pdf(path)
        check('DOCUMENT '+doc+' ' in source, doc)
        file_rev = re.search(r'_REV(\d+)\.pdf$',path)
        if file_rev:
            check(file_rev[1]==get(source,r'REVISION (\d+) DATE'),doc+' revision')
        return source
    sd, dap, pr = 'SDC-02', 'DAP-2', 'PR-07'
    geo, survey, erc = 'GEO-2026-071', 'CDDC-SV-2026-041', 'ERC-07'
    s, d, review, g, sv, e = map(issue, (sd,dap,pr,geo,survey,erc))
    owner = 'OBD-CDDC-B'
    ob = word('project/*_admin/OBD*.docx')
    rfi = word('project/*_admin/RFI*.docx')
    check('Status: CLOSED' in rfi and 'erected geometry is accepted' in rfi, 'RFI disposition')
    arch, frame, pc = [norm(text('project/*_drawings/*/'+n+'_*.dxf')) for n in ('A-101','S-201','PC-101')]
    ticket = book('project/*_shop/PCS*.xlsx','PANEL CASTING')
    mech = book('project/*_drawings/M-*.xlsx','RTU SCHEDULE')
    prices = book('project/*_procurement/PROC*.xlsx','RATES')
    bds, rpc = 'BDS-2026-DT','RPC-CAT-2026'
    bd = pdf('project/*_vendor/BDS*.pdf')
    rp = pdf('project/*_vendor/RPC*.pdf')
    for vendor,doc in ((bd,bds),(rp,rpc)):
        rev = get(vendor,r'REVISION (\d+) DATE')
        match(trans,'/'+re.escape(doc.split('-')[0])+r'[-\w]+_REV'+rev+r'\.pdf - ISSUED')
    check(get(review,r'SDC-02 Rev (\d+)')==get(s,r'SDC-02 REVISION (\d+)'), 'criteria revision')
    for section in range(1,12):
        match(s, rf'(?<!\S){section}\. [A-Z]')
    us = 'UFC 3-301-01'
    fema = 'FEMA P-2192-V1'
    nehrp = 'FEMA P-2082-1'
    table = pdf('library/UFC_*.pdf',[68,75,76,77,78])
    example = pdf('library/FEMA_P-2192*.pdf',[7,8,38,39,40])
    drift = pdf('library/FEMA_P-2082*.pdf',[13])
    check('Bearing Wall Systems' in table and 'Figure 3-1 Anchorage' in table and
          'Wall seismic weight tributary to roof' in example and '7.6.1' in example and
          'TABLE 12.12-1' in drift, 'reference copies')

    code = get(s,r'are those of (ASCE/SEI [\d-]+)')
    row(sd,1,'Governing building code',get(s,r'building code is the (\d+ IBC)'))
    row(sd,1,'Seismic design and load combinations',code)
    row(sd,1,'Concrete design',get(s,r'Concrete design is to (ACI [\d-]+)'),walls)
    row(sd,1,'Steel deck standard',get(s,r'diaphragms are to (AISI S\d+)'),deck)
    risk = get(s,r'assigned Risk Category ([IV]+)')
    ie = get(s,r'Ie = ([\d.]+) ')
    site = get(g,r'this parcel is Site Class (\w+)')
    check(risk==get(ob,r'assigned Risk Category ([IV]+)') and site==get(s,r'site class is Site Class (\w+)'),
          'risk or site class')
    row(owner,'1.4','Emergency communications occupancy','Risk Category '+risk)
    row(sd,2,'Risk category',risk)
    row(sd,2,'Seismic importance factor Ie under '+get(s,r'11\.5\.1, (Table [\d.-]+)\)'),ie)
    row(geo,4,'Measured site class',site)
    row(geo,4,'Reported shear wave velocity',get(g,r'Vs,100 = (\d+ ft/s)'),both,'soft')
    row(sd,3,'Site class for spectral inputs',site)
    lat, lon = match(s,r'latitude ([-\d.]+), longitude ([-\d.]+) ').groups()
    row(sd,3,'Site coordinates',lat+', '+lon)
    std = code.replace('/SEI ','')
    title = 'USGS_'+std+'_RiskCat'+risk+'_SiteClass'+site+'_'+lat+'_'+lon
    hazard = json.loads(data('project/*_seismic/'+title+'.json'))
    req = hazard['request']
    arg = req['parameters']
    check(req['referenceDocument']==std and req['status']=='success' and
          (arg['riskCategory'],arg['siteClass'],arg['latitude'],arg['longitude'])==
          (risk,site,float(lat),float(lon)), 'USGS request')
    hv = hazard['response']['data']
    for key in ('sds','sd1','s1','ss','tl','sdc'):
        row(title,'response.data.'+key,'Seismic design category' if key=='sdc' else
            'Mapped input '+key.upper() if key in ('s1','ss') else 'Design input '+key.upper(),
            hv[key],both,'soft' if key in ('s1','ss','tl') else 'hard')
    match(s,r'using both SDS and SD1. the more severe governs')
    row(sd,3,'Seismic design category per '+get(s,r'Section ([\d.]+) using both'),'Use the more severe category from SDS and SD1')
    check('bearing-wall shear walls' in s and 'NO INTERIOR SHEAR WALLS' in frame,'bearing walls')
    row(sd,4,'Seismic force-resisting system','Perimeter precast bearing-wall shear walls',walls)
    row('S-201','Note 5','Lateral resistance','Exterior precast walls only',walls)
    row(sd,4,'Wall system selection','Minimize cost subject to category, height and connection qualification',walls)
    row(sd,4,'Bare deck classification under '+get(s,r'flexible-diaphragm structure under ASCE/SEI 7-22 Section ([\d.]+)\.'),'Flexible',deck)
    threshold, reduction = match(s,r'factor is ([\d.]+) or greater it may be reduced by ([\d.]+) ').groups()
    row(sd,4,'Optional reduction in collector overstrength',reduction+' for tabulated Omega0 >= '+threshold,deck)
    check('subtracting' in table and 'includes precast' in table,'UFC footnotes b and h')
    row(us,'Table 3-1 footnote b','Flexible diaphragm overstrength reduction','Permitted for qualifying tabulated factors',deck)
    width, length = match(arch,r"FOOTPRINT (\d+)'-0.*?\(E-W\) x (\d+)'-0").groups()
    height, top = match(arch,r"TOP OF ROOF DECK EL\. \+(\d+)'-0.*?TOP OF PARAPET EL\. \+(\d+)'-0").groups()
    row('A-101','Note 1','Plan dimensions',width+' ft E-W by '+length+' ft N-S')
    row('A-101','Note 2','Roof deck elevation',height+' ft')
    row('A-101','Note 2','Parapet top elevation',top+' ft',walls)
    check(hv['sdc']=='D' and risk=='III' and 'I or II III IV' in drift,'review category-dependent columns')
    rates = {mark:(desc,unit,rate) for item,mark,desc,unit,rate in prices if mark and rate}
    options = {key for key in rates if key.endswith('_precast')}
    check(system is None or system in options,'system code')
    allowed = []
    for key, label in (('ordinary_precast','Ordinary precast'),('intermediate_precast','Intermediate precast'),
                       ('special_precast','Special reinforced concrete')):
        check(key in rates and rates[key][0].startswith(label),key)
        idx,r,om,cd,cap = match(table, r'(\d+)\. '+label+r' shear walls.{0,55}? (\d+) (\d+-\d+/\d+) (\d+) NL (?:NL|NP) (NP|\d+)').groups()
        clause = 'Table 3-1, A.'+idx
        if cap=='NP':
            row(us,clause,label+' walls in SDC '+hv['sdc'],'Not permitted',walls)
            continue
        if int(height)>int(cap) or system and system!=key:
            continue
        allowed.append(key)
        whole, a, b = re.split('[-/]',om)
        omega = int(whole)+int(a)/int(b)
        row(us,clause,label+' wall coefficients',f'R = {r}, Omega0 = {omega:g}, Cd = {cd}',walls)
        row(us,clause,label+' wall height limit in SDC '+hv['sdc'],cap+' ft',walls)
        if key.startswith('special'):
            row(us,'Table 3-1 footnote h','Special structural wall construction','Precast included',walls)
        row('PROC-114','RATES',label+' detailing premium',f'USD {rates[key][2]:g} per erected panel',walls)
    check(allowed, 'no qualifying system')

    row('A-101','Note 3','Roof dead load',get(arch,r'MEP\) = (\d+ PSF)'),deck)
    row('A-101','Note 4','Equipment operating weights',get(arch,r'SCHEDULE. SEE (M-\d+)'),deck)
    thick, weight = match(arch,r'EXTERIOR WALLS ARE (\d+)" .*?PANELS, (\d+) PSF').groups()
    t, density, ht, psf = match(ticket[1][0],r'Thickness (\d+) in .*?(\d+) pcf.*?height (\d+) ft.*?weight (\d+) psf').groups()
    check((t,ht,psf)==(thick,top,weight) and int(t)*int(density)==12*int(psf) and
          get(s,r'perimeter (\d+) in solid')==t,'wall properties')
    row('A-101','Note 5','Precast wall thickness',t+' in',walls)
    row('A-101','Note 5','Precast face weight',weight+' psf',walls)
    row('PCS-014','PANEL CASTING','Concrete unit weight',density+' pcf',walls)
    row('PC-101','Note 1','Nominal precast panel width',get(pc,r"NOMINAL (\d+)'-0")+' ft',walls)
    row('PC-101','Note 2','Vertical support at roof','Panels span vertically to roof diaphragm',walls)
    row('PC-101','Note 5','Erected panel locations','Refer to '+get(pc,r'SEE (ERL-[\d-]+) FOR ERECTED POSITIONS'),walls)
    row('A-101','Note 6','Wall opening dimensions','As-built survey, RFI and erection log',walls)
    phase1 = get(ob,r'total operating weight of (\d+) kips')
    phase2 = get(ob,r'Phase 2 reserves .*? of (\d+) kips each')
    units = [r for r in mech if r[0] and str(r[0]).startswith('RTU-')]
    total = sum(r[4] for r in units if r[5]=='1')
    check(total==1000*int(phase1)==next(r[4] for r in mech if 'TOTAL' in str(r[1]))
          and {r[4] for r in units if r[5]=='2'}=={1000*int(phase2)},'operating weights')
    row(owner,'2.2','Phase one operating load',phase1+' kip',deck)
    row(owner,'2.2','Future load without strengthening',phase2+' kip per reserved unit',deck)
    for tag,_,x,y,lb,phase,_ in units:
        row('M-601','RTU SCHEDULE',tag+' operating weight and location',f'Phase {phase}, {lb} lb at ({x}, {y}) ft',deck)
    row(survey,2,'Delivered coordinates','Scanner frame in feet',walls)
    cutoff = get(sv,r'intensity above (\d+)')
    controls = list(csvrows('project/*_survey/CP*.csv'))
    for c in controls:
        coords = match(sv,c['target']+r' ([\d.]+) ([\d.]+) ([\d.]+)').groups()
        check(list(map(float,coords))==[float(c[k+'_ft']) for k in 'xyz'] and cutoff in c['note'],'scan control')
    row(survey,3,'Building grid registration',f'{len(controls)} spherical targets, intensity > {cutoff}',walls)
    row(survey,3,'Building coordinates','Inside face at grid 1/A, east X, north Y, up Z',walls)
    row(survey,4,'Governing geometry','Use scan for erected panel positions',walls)
    row('RFI-041','Response','Accepted field changes','Use erected geometry in the scan and erection log',walls)
    log = list(csvrows('project/*_shop/ERL*.csv'))
    seen = {}
    for rec in log:
        key = rec['panel']
        if not rec['erected_start_ft']:
            continue
        loc = (float(rec['erected_start_ft']),float(rec['erected_width_ft']))
        check(seen.setdefault(key,loc)==loc,'inconsistent erection records')
        if rec['surveyor_note']=='as detailed' or key in [c[2] for c in records if c[1]=='ERL-2026-08']:
            continue
        row('ERL-2026-08',key,'Erected opening station and width',f'{loc[0]:g} ft start, {loc[1]:g} ft wide',rec['wall'])
    key, ft, inch = match(rfi,r'clear opening at (\S+) measures (\d+) ft (\d+) in').groups()
    check(seen[key][1]==int(ft)+int(inch)/12,'field dock opening')
    row('RFI-041','Question',key+' erected dock opening',f'{ft} ft {inch} in','S')
    changes = re.findall(r'(?:louver|opening) ([A-Z]+-\d+)\b[^.]{1,90}?(?:at|to) (\d+) ft',rfi)
    check(changes and all(k in dict(changes) for k in seen if k in rfi.split('Response (')[-1]), 'accepted openings')
    for key,ft in changes:
        check(seen[key][1]==int(ft),'field opening '+key)
        side = next(r['wall'] for r in log if r['panel']==key)
        row('RFI-041','Response',key+' accepted width',ft+' ft',side)
    for panel,side,_,_,opening,rev,_,note in ticket[4:]:
        if note and 'recast' in note:
            tag,wide,high = match(opening,r"(\S+) louver (\d+)'-0. x (\d+)'-0").groups()
            check(int(wide)==seen[tag][1] and 'Rev '+rev in note,'recast louver')
            row('PCS-014','PANEL CASTING',f'{panel} Rev {rev} louver {tag}',f'{wide} by {high} ft',side)

    traditional = get(s,r'designed by the traditional provisions of ASCE/SEI 7-22 Sections ([\d.]+ and [\d.]+)\.')
    row(sd,5,'Bare steel deck design method',code+' Sections '+traditional,deck)
    row(sd,5,'Collectors and drag struts','Amplify forces including connections to vertical elements',deck)
    row(sd,5,'Continuous chords','Every diaphragm boundary and all sides of roof openings',deck)
    row(sd,5,'Continuous drag struts across wall openings','Width >= '+get(s,r'every wall opening (\d+ ft)'),both)
    row(sd,6,'Wall anchorage','Include flexible diaphragm ka per '+get(s,r'Section ([\d.]+), including the amplification ka'))
    row(sd,6,'Continuous diaphragm ties','Provide across diaphragm through subdiaphragms')
    row(sd,6,'Subdiaphragm length-to-depth limit',code+' Section '+get(s,r'length-to-depth ratio of ASCE/SEI 7-22 Section ([\d.]+)\. '))
    row(sd,6,'Parapet inertia','Include cantilever lever action in roof weight and wall anchorage')
    row(us,'Figure 3-1','Anchorage span Lf','Measure parallel to the anchored wall between transverse supports')
    row(fema,'7.6.1 Step 1','Wall weight tributary to roof','Wall face weight times total height squared over twice deck height')
    row(fema,'7.6.1 Step 1','Direction-specific diaphragm weight','Exclude the walls resisting in-plane forces',deck)
    ct,exponent = match(example,r'= ([\d.]+)\(\d+\)([\d.]+) ?=.*?sec \(ASCE/SEI 7-22 Eq\. 12\.8-7\)').groups()
    row(fema,'7.6.1 Step 2','Approximate period for bearing walls',f'Ta = {ct} h_n^{exponent} in seconds for height in feet')
    row(fema,'7.6.1 Step 2','Short-period response coefficient','SDS Ie / R subject to applicable bounds')
    row(fema,'7.6.1 Step 2','Equivalent lateral base shear','Cs times effective seismic weight')
    row(fema,'7.6.1 Step 3','Vertical distribution','Single roof level')
    row(fema,'7.6.1 Step 4','One-storey diaphragm inertia','Cs times tributary diaphragm weight before bounds',deck)
    lower,upper = match(example,r'Fpx shall not be less than Fx or ([\d.]+)SDSIewpx.*?greater than ([\d.]+)SDSIewpx').groups()
    row(fema,'7.3.1 Step 4','Diaphragm force minimum','Check Fx and '+lower+' SDS Ie wpx',deck)
    row(fema,'7.3.1 Step 4','Diaphragm force upper bound',upper+' SDS Ie wpx',deck)
    row(fema,'7.3.1 Step 7','Collector action in SDC '+hv['sdc'],'Apply overstrength to collectors and their connections',deck)
    row(owner,'3.1','Roof serviceability','Maintain panel stability and avoid permanent roof deformation')
    row(sd,7,'Storey drift check','All other structures, amplified design drift',walls)
    row(nehrp,'Table 12.12-1','Storey drift limit for Risk Category '+risk,
        get(drift,r'All other structures [\d.]+hsx ([\d.]+hsx)'),walls)
    row(sd,7,'Maximum amplified diaphragm deflection plus wall drift',get(s,r'permissible value is ([\d.]+ in)'))
    row(sd,7,'Panel top displacement','Apply Cd / Ie to diaphragm deflection plus supporting wall drift')
    ecc = get(s,r'eccentricity of (\d+) %')
    check(ecc==get(d,r'mass equal to (\d+) %'),'eccentricity')
    row(sd,8,'Accidental eccentricity per '+get(s,r'Section ([\d.]+) with an eccentricity'),ecc+'% of transverse plan dimension, both signs')
    row(sd,8,'Torsional amplification','Apply where required by '+code+' Section '+get(s,r'amplified where Section ([\d.]+) requires'))
    row(sd,8,'Orthogonal combination',get(s,r'requires the ([\d %/]+) orthogonal'))
    cases = re.findall(r'(S\d+) ([XY]) ([-+]1) (\w+) ([-/\d]+) (final|erection)',s)
    check(len(cases)==len(set(re.findall(r'\bS\d{2}\b',s))) and cases,'load case table')
    for stage in ('base','future','erection'):
        group = [a for a,x,sign,m,o,k in cases if m==stage]
        check(group,'mass case')
        row(sd,8,stage.capitalize()+' mass cases',', '.join(group))
    row(sd,9,'Single design format across loads and capacities',get(s,r'may work in (LRFD)'))
    row(sd,10,'Diaphragm analysis protocol',get(s,r'project protocol (DAP-\d+)'))
    check('envelope of the flexible, rigid and semi-rigid' in review and 'Accepted by the Engineer' in review,'peer resolution')
    row(pr,'Requirement','Governing forces','Envelope of flexible, rigid and semi-rigid results')
    row(pr,'Requirement','Deflections','Semi-rigid model with the erected geometry')

    row(dap,2,'Two-stage analysis','Condense wall segments first, then support roof on segment springs')
    row(dap,3,'Cantilever height','Foundation to deck, excluding parapet',walls)
    row(dap,3,'Concrete strength',get(d,r"f'c = ([\d,]+ psi)"),walls)
    row(dap,3,'Concrete stiffness',get(d,r"(Ec = [^,]+,[^,]+ psi) for"),walls)
    row(dap,3,'Concrete shear modulus',get(d,r'(Gc = Ec/[\d.]+)'),walls)
    row(dap,3,'Shear area fraction',get(d,r'Av = (\d+/\d+) of the gross area'),walls)
    row(dap,3,'Cracked inertia',get(d,r'I taken as ([\d.]+ Ig)'),walls)
    row(dap,3,'Spandrel opening','Keep segment length and scale flexural and shear rigidity by solid height fraction',walls)
    row(dap,3,'Panel joint springs','Connector count times stiffness acting on vertical edge slip',walls)
    row(dap,3,'Segment condensation','Common lateral displacement at chord, recover panel and joint forces',walls)
    row(dap,3,'Tie-down action','Base moment over '+get(d,r'lever arm of ([\d.]+)')+' panel length plus coupling axial force',walls)
    row(dap,4,'Membrane discretisation',get(d,r'mesh on a (\d+ ft square grid)'),deck)
    row(dap,4,'Roof voids','Remove elements with centroid in an opening',deck)
    row(dap,4,'Smeared sheet axial rigidity',get(d,r'A′ = ([\d,]+ kip/in)'),deck)
    row(dap,4,'Membrane integration',get(d,r'Integration is (.+?Gauss)'),deck)
    row(dap,4,'Attachment stiffness',"Assign G' by zone with zero Poisson ratio",deck)
    row(dap,4,'Axial bar modulus',get(d,r'area and E = ([\d,]+ ksi)'),deck)
    row(dap,4,'In-plane springs','Distribute all wall springs by tributary node length, including perpendicular lines')
    row(dap,5,'Diaphragm mass','Net roof dead load, units at actual locations and tributary perpendicular wall weight',deck)
    row(dap,5,'Parallel wall mass','Carry inertia directly into resisting springs',walls)
    row(dap,5,'Accidental torsion',ecc+'% eccentricity, mass-proportional rotational field about mass centre')
    row(dap,5,'Rigid-model torsion amplification cap Ax',get(d,r'capped at ([\d.]+)\. '))
    row(dap,'6.1','Zone design unit shear','Maximum section mean of absolute flows over both mesh directions',deck)
    row(dap,'6.2','Deflection and drift','Semi-rigid response at installed stiffness')
    row(dap,'6.3','Design forces','Envelope over three idealisations for zones, lines, segments and axial members')
    row(dap,'6.3','Flexible model','Simple span, net depth for shear and chord force, omit accidental torsion')
    check(len(rigid)==1,'superscript on the rigid multiplier')
    row(dap,'6.3','Rigid model membrane stiffness multiplier',rigid[0],deck)
    row(dap,'6.4','Orthogonal demand','Add '+get(d,r'plus ([\d.]+) times the demands')+' companion demand at matching sign, mass and stage')

    spacing = get(frame,r"JOISTS AT (\d+)'-0")
    check(spacing==get(bd,r'SPAN (\d+) ft'),'deck span')
    row('S-201','Note 1','Bare Type B deck span',spacing+' ft north-south',deck)
    row('S-201','Note 2','Attachment zones','Deduct roof openings from each zone area',deck)
    row('S-201','Note 3','Axial members','Use scheduled run extents, omitted lines have zero resistance',deck)
    row('S-201','Note 4','Wall anchorage points','Joist seats and continuous ties at each subdiaphragm')
    row(bds,'Table 4','LRFD shear resistance factor',get(bd,r'design use φ = ([\d.]+)'),deck)
    row(bds,'Table 4','Deck applicability','Bare mechanically fastened steel, at least three spans',deck)
    patterns = re.findall(r'\b(P\d+) (\d+/\d+) (#[^()]+?\(\d+ per span\)) (\d+) ([\d.]+)',bd)
    check({k for k,*_ in patterns}=={k for k in rates if k.startswith('P')} and patterns,'attachment schedule')
    for key,fast,side,sn,gp in patterns:
        check(fast in rates[key][0] and side in rates[key][0],'attachment description')
        row(bds,'Table 4',key+" nominal shear and stiffness",f"Sn = {sn} plf, G' = {gp} kip/in",deck)
    row(rpc,2,'Joint connector LRFD shear factor',get(rp,r'Use φ = ([\d.]+) for shear'),walls)
    row(rpc,2,'Uniform connectors per joint',get(rp,r'joint may carry (\d+ to \d+) connectors'),walls)
    for key,desc in ((k,d) for k,(d,unit,price) in rates.items() if k.startswith(('JC','BA','WA'))):
        search = re.escape(key+' '+desc)+' '
        if key.startswith('JC'):
            vn,k,kind=match(rp,search+r'(\d+) (\d+) (\w+) precast').groups()
            row(rpc,2,key+' '+kind+' joint connector',f'Vn = {vn} kip, k = {k} kip/in',walls)
        else:
            row(rpc,5 if key.startswith('BA') else 7,key+' nominal tension',get(rp,search+r'([\d.]+) ')+' kip',walls)
    row(rpc,2,'Special precast joint qualification',get(rp,r'The (RPC-[\w]+) is the only connector'),walls)
    row(rpc,5,'Base tie-down quantity',get(rp,r'TIE-DOWNS \(([^)]+)\)'),walls)
    row(rpc,7,'Uniform wall anchorage spacing',get(rp,r'spacings on this project are ([^.]+)'),walls)
    row(rpc,7,'LRFD factor for tie-downs and wall anchors',get(rp,r'Use φ = ([\d.]+) in LRFD'),walls)
    law = text('library/*1926.704*.xml')
    check('permanent connections are completed' in law and '29 CFR 1926.704(a)' in e,'temporary support')
    row('29 CFR','1926.704(a)','Temporary support','Prevent collapse and overturning until permanent connections are complete',walls)
    row(erc,2,'Minimum capacity per raking brace',get(e,r'capacity, each (\d+ kip)'),walls)
    row(erc,2,'Maximum brace spacing',get(e,r'spacing along the wall (\d+ ft)'),walls)
    row(erc,2,'Brace removal','Only after deck fastening in the bay',walls)
    row(erc,3,'Construction earthquake load multiplier',get(e,r'taken as ([\d.]+) times'))
    row(erc,3,'Construction load parameters','Retain importance, response modification and accidental torsion')
    edge = get(e,r'east of grid line X = (\d+ ft)')
    check(any('X = '+edge in r['surveyor_note'] for r in log),'erection stage edge')
    row(erc,4,'Erection stage diaphragm boundary','No diaphragm restraint of walls east of X = '+edge)
    row(owner,'5.6','Delegated lateral design','Enforce capital cap for full delegated scope')
    row(sd,11,'Lateral package cost','Use installed rates and limit in PROC-114')
    cap, = [r[4] for r in prices if str(r[0]).startswith('CAPITAL CAP')]
    row('PROC-114','RATES','Installed lateral cost cap',f'USD {cap:g}')
    rules = next(r[1] for r in prices if str(r[0]).startswith('Quantity basis'))
    for item in rules.rstrip('.').split(';'):
        row('PROC-114','RATES','Quantity basis for '+item.strip().split(' on ')[0].replace(' is paid',''),
            item.strip(),deck if item.strip().startswith(('deck','chords')) else walls)
    check(len(records)==len(set(map(tuple,records))),'duplicate requirement')
    return records
