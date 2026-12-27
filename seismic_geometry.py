def read_geometry(root):
    """Read the issued rectangular roof, erected openings, original panel marks and member axes in feet."""
    from collections import defaultdict
    from pathlib import Path
    import csv, hashlib, io, itertools, json, math, re, shutil, subprocess, zipfile
    from xml.etree import ElementTree as ET
    import numpy as np

    root = Path(root)
    sources = {}

    def require(test, what):
        if not test:
            raise ValueError(what)

    def file(pattern):
        matches = list(root.glob(pattern))
        require(len(matches)==1, f'Expected one document matching {pattern}')
        p = matches[0]
        require(not p.is_symlink() and p.resolve().is_relative_to(root.resolve()) and p.is_file(), pattern)
        data = p.read_bytes()
        sources[str(p.relative_to(root))] = hashlib.sha256(data).hexdigest()
        return data

    def pdf(pattern):
        data = file(pattern)
        if shutil.which('pdftotext'):
            raw = subprocess.run(['pdftotext','-layout','-','-'], input=data,
                                 stdout=subprocess.PIPE,check=True,timeout=15).stdout.decode()
        else:
            import fitz
            with fitz.open(stream=data,filetype='pdf') as doc:
                raw = ' '.join(p.get_text() for p in doc)
        return ' '.join(raw.split())

    def find(rx, text):
        result = re.search(rx, text, re.I)
        require(result, 'Missing instruction '+rx)
        return result[1]

    def csvrows(pattern):
        return list(csv.DictReader(io.StringIO(file(pattern).decode('utf-8-sig'))))

    def office_text(xml):
        return ''.join(e.text or '' for e in xml.iterfind('.//{*}t'))

    def drawing(prefix):
        raw = file('project/10_drawings/*/'+prefix+'*.dxf').decode('utf-8-sig').splitlines()
        pairs = [(int(k),v.strip()) for k,v in zip(raw[::2],raw[1::2])]
        require(pairs[pairs.index((9,'$INSUNITS'))+1]==(70,'2'), 'DXF units must be feet')
        rows = []
        for k,v in pairs[pairs.index((2,'ENTITIES'))+1:]:
            if k==0:
                if v=='ENDSEC':
                    break
                rows.append(defaultdict(list))
            rows[-1][k].append(v)
        result = defaultdict(list)
        for row in rows:
            kind,layer = row[0][0],row[8][0]
            if kind=='TEXT':
                result[layer,'text'].append((row[1][0],float(row[10][0]),float(row[20][0])))
            elif kind=='LINE':
                result[layer,'line'].append([float(row[k][0]) for k in (10,20,11,21)])
            elif kind=='LWPOLYLINE' and layer in ('WALL','DECK','OPENING','ROOF'):
                pts = list(zip(map(float,row[10]),map(float,row[20])))
                x,y = map(sorted,map(set,zip(*pts)))
                require(len(x)==len(y)==2 and len(set(pts))==4 and not any(map(float,row[42])),
                        'Expected rectangular issued boundaries')
                result[layer,'box'].append([x[0],y[0],x[1],y[1]])
        return result

    def area(box):
        return max(0.,box[2]-box[0])*max(0.,box[3]-box[1])

    def overlap(a,b):
        return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])

    def ring(b):
        l,s,r,n = b
        return [[l,s],[r,s],[r,n],[l,n],[l,s]]

    def contains(rect,x,y):
        return rect[0]<x<rect[2] and rect[1]<y<rect[3]

    template = json.loads(file('templates/design_record.json'))
    sdc = pdf('project/30_seismic/SDC*.pdf')
    dap = pdf('project/30_seismic/DAP*.pdf')
    survey = pdf('project/20_survey/*.pdf')
    drag = float(find(r'opening (\d+(?:\.\d+)?) ft wide or wider',sdc))
    mesh = float(find(r'(\d+(?:\.\d+)?) ft square grid',dap))
    require('solid fraction' in dap.lower() and 'opening removed' in dap.lower(), 'Review analysis protocol')
    require('continuous chords' in sdc.lower() and 'every roof opening' in sdc.lower(), 'Review edge ties')
    with zipfile.ZipFile(io.BytesIO(file('project/00_admin/RFI*.docx'))) as z:
        rfi = office_text(ET.fromstring(z.read('word/document.xml')))
    require(all(w in rfi.lower() for w in ('accepted','erected geometry','scan','erection log')),
            'Erected dimensions need confirmation')
    ar,fr,pc,el = map(drawing,('A-101','S-201','PC-101','PC-301'))
    inner,outer = sorted(ar['WALL','box'],key=area)
    require(inner[:2]==[0,0] and sorted(fr['WALL','box'])==sorted(pc['WALL','box'])==sorted(ar['WALL','box']),
            'Conflicting inner wall reference')
    width,depth = inner[2:]
    thick = round((inner[0]-outer[0])*12,6)
    require(all(abs(abs(x-y)*12-thick)<1e-5 for x,y in zip(inner,outer)), 'Variable thickness')
    holes = ar['ROOF','box']
    require(sorted(holes)==sorted(fr['ROOF','box']), 'Roof openings disagree')
    zones = {}
    for name,x,y in fr['DECK','text']:
        if name in template['deck_zones']:
            zones[name], = [b for b in fr['DECK','box'] if contains(b,x,y)]
    require(set(zones)==set(template['deck_zones']), 'Deck zone names')
    for group in (holes,list(zones.values())):
        require(all(overlap(inner,b)==area(b) for b in group) and
                not any(overlap(a,b) for a,b in itertools.combinations(group,2)), 'Overlapping or exterior boundaries')
    net = area(inner)-sum(map(area,holes))
    areas = {k:area(b)-sum(overlap(b,h) for h in holes) for k,b in zones.items()}
    require(abs(sum(areas.values())-net)<1e-5, 'Incomplete roof zones')
    grid = {'x':{},'y':{}}
    for label,x,y in fr['GRID','text']:
        if x<0 or x>width:
            grid['y'][label] = y
        elif y<0 or y>depth:
            grid['x'][label] = x
    for i,dim in enumerate('xy'):
        require(set(grid[dim].values())=={l[i] for l in fr['GRID','line'] if l[i]==l[i+2]}, 'Grid mismatch')
    wall_lines = {}
    for wall,a,b,n in [('S',[0,0],[width,0],[0,1]), ('N',[0,depth],[width,depth],[0,-1]),
                       ('W',[0,0],[0,depth],[1,0]), ('E',[width,0],[width,depth],[-1,0])]:
        i = int(a[0]==b[0])
        j = 1-i
        stations = sorted({v[i] for v in fr['JOIST','line'] if v[i]==v[i+2] and a[j] in (v[j],v[j+2])})
        require(stations and min(stations)>0 and max(stations)<math.dist(a,b),'check framing endpoints')
        wall_lines[wall] = dict(ends=[a,b],normal=n,length=math.dist(a,b),support_ft=stations)
    require(set(wall_lines)==set(template['wall_lines']), 'Unexpected exterior lines')

    notes = ' '.join(t for t,x,y in pc['NOTE','text'])
    nominal = float(find(r"NOMINAL\s+([\d.]+)'",notes))
    require(float(find(r'PANELS ARE\s+([\d.]+)"',notes))==thick, 'Precast thickness')
    levels,roof_levels,details = {},set(),{}
    for t,x,y in el['TEXT','text']:
        if 'WALL ELEVATION' in t:
            row, = [r for r in el['WALL','box'] if r[1]>y and r[1]==min(v[1] for v in el['WALL','box'] if v[1]>y)]
            wall = t.split()[0]
            require(row[2]-row[0]==wall_lines[wall]['length'], 'Elevation width')
            levels[wall] = row
            roof_levels.update(v[1]-row[1] for v in el['ROOF','line'] if row[1]<v[1]<row[3])
    top, = set(b[3]-b[1] for b in levels.values())
    deck, = roof_levels
    for tag,x,y in el['OPENING','text']:
        wall, = [w for w,b in levels.items() if contains(b,x,y)]
        left,bottom,right,upper = next(b for b in el['OPENING','box'] if contains(b,x,y))
        details[tag] = dict(wall=wall, detailed_start_ft=left, detailed_end_ft=right,
                            sill_ft=bottom-levels[wall][1],head_ft=upper-levels[wall][1])
    for other in (ar,fr):
        require(sorted(other['OPENING','box'])==sorted(pc['OPENING','box']), 'Detailed wall openings')
    for label,x,y in pc['OPENING','text']:
        d = details[label.split()[0]]
        i = int(d['wall'] in 'WE')
        j = 1-i
        baseline = wall_lines[d['wall']]['ends'][0][j]
        require(any(abs(b[j]+b[j+2]-2*baseline)<1e-6 and b[i]==d['detailed_start_ft'] and
                    b[i+2]==d['detailed_end_ft'] for b in pc['OPENING','box']), 'Erection plan vs. elevation')
    log = csvrows('project/60_shop/*Erection*csv')
    openings,changes = {},{}
    for row in sorted(log,key=lambda r:r['date']):
        tag = row['panel']
        if not row['erected_start_ft']:
            continue
        d = details[tag]
        a,L = float(row['erected_start_ft']),float(row['erected_width_ft'])
        require(d['wall']==row['wall'] and d['detailed_start_ft']==float(row['detailed_start_ft']),tag)
        b = a+L
        openings[tag] = dict(d,start=a,length=L,end=b,center_ft=(a+b)/2,
                             kind='spandrel' if d['sill_ft'] else 'ground',log_date=row['date'])
    require(set(openings)==set(details), 'Erection log coverage')
    for tag,o in openings.items():
        before = [o['detailed_start_ft'],o['detailed_end_ft']]
        after = [o['start'],o['end']]
        if before!=after:
            changes[tag] = dict(wall=o['wall'],detailed=before,erected=after,
                                delta_width_ft=o['length']-before[1]+before[0],named_by_rfi=tag in rfi)

    # Preserve the ticket and drawing centers. The erected geometry does not locate every internal seam.
    with zipfile.ZipFile(io.BytesIO(file('project/60_shop/*Tickets*.xlsx'))) as z:
        doc = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
        shared = ([office_text(si) for si in ET.fromstring(z.read('xl/sharedStrings.xml'))]
                  if 'xl/sharedStrings.xml' in z.namelist() else [])
        tickets = {}
        for row in doc.findall('./{*}sheetData/{*}row'):
            cells = {}
            for c in row.findall('./{*}c'):
                val = c.findtext('./{*}v') or office_text(c)
                cells[re.sub(r'\d','',c.attrib['r'])] = shared[int(val)] if c.get('t')=='s' else val
            if cells.get('B') in wall_lines:
                tickets[cells['A']] = cells
    panels = {}
    for tag,x,y in pc['PANEL','text']:
        t = tickets[tag]
        wall = t['B']
        i = int(wall in 'WE')
        center,L = (x,y)[i],float(t['C'])
        s = center-L/2
        j = 1-i
        base = wall_lines[wall]['ends'][0][j]
        joints = {line[i] for line in pc['JOINT','line'] if line[i]==line[i+2] and
                  min(line[j],line[j+2])<=base<=max(line[j],line[j+2])}
        require(s in joints and s+L in joints and float(t['D'])==top, 'Detailed ticket mismatch '+tag)
        panels[tag] = dict(wall=wall,start=s,length=L,center_ft=center,rev=t.get('F',''),
                           ticket_opening=t.get('E',''))
    require(set(panels)==set(tickets), 'Shop and erection panel marks')
    for wall,w in wall_lines.items():
        i = int(wall in 'WE')
        w['axis'] = 'XY'[i]
        w['panel_count_detailed'] = sum(p['wall']==wall for p in panels.values())

    piers,segments = {},{}
    for wall,w in wall_lines.items():
        spans,groups = [],[]
        start = 0.
        def add_span(a,b,kind,solid=1.):
            if b<=a:
                return
            run = dict(id=f'{wall}-P{len(spans)+1:02d}',start=a,length=b-a,kind=kind)
            spans.append(run)
            if not groups or abs(groups[-1]['start']+groups[-1]['length']-a)>1e-6:
                groups.append(dict(start=a,length=0.,panels=[]))
            g = groups[-1]
            g['length'] = b-g['start']
            for k in range(math.ceil((b-a)/nominal)):
                s = a+k*nominal
                length = min(nominal,b-s)
                g['panels'].append(dict(id=f"{run['id']}.{k+1}",start=s,length=length,kind=kind,
                                        center_ft=s+length/2,solid_fraction=solid))
        for o in sorted((v for v in openings.values() if v['wall']==wall),key=lambda v:v['start']):
            a,b = o['start'],o['end']
            require(start<=a<b<=w['length'] and 0<=o['sill_ft']<o['head_ft']<deck, 'Opening extents')
            add_span(start,a,'pier')
            if o['sill_ft']>0:
                add_span(a,b,'spandrel',1-(o['head_ft']-o['sill_ft'])/deck)
            start = b
        add_span(start,w['length'],'pier')
        w['panel_count_model'] = sum(len(g['panels']) for g in groups)
        piers[wall],segments[wall] = spans,groups

    # Match scheduled ranges to physical wall openings, including struts that meet over an opening.
    rows = defaultdict(list)
    for text,x,y in fr['NOTE','text']:
        rows[y].append((x,text))
    lines = {}
    for row in rows.values():
        fields = [v for x,v in sorted(row)]
        if fields[0] not in template['collector_lines']:
            continue
        tag,along,at,start,end,typ = fields
        axis,value = at.split('=')
        i = int(axis.strip()=='X')
        constant,a,b = [float(v.strip().rstrip("'")) for v in (value,start,end)]
        require(b>a and '('+'XY'[i]+')' in along, 'Member orientation '+tag)
        ends = [[constant,t] if i else [t,constant] for t in (a,b)]
        kind = ('chord' if 'CHORD' in typ else 'drag' if 'DRAG' in typ else 'opening' if 'OPENING' in typ else '')
        require(kind, 'Unknown member type')
        wall,marks = None,[]
        if kind!='opening':
            wall, = [w for w,r in wall_lines.items() if r['axis']=='XY'[i] and r['ends'][0][1-i]==constant]
            if kind=='chord':
                require(ends==wall_lines[wall]['ends'], 'Discontinuous chord '+tag)
            else:
                marks = [k for k,o in openings.items() if o['wall']==wall and o['length']>=drag
                         and min(b,o['end'])>max(a,o['start'])]
        lines[tag] = dict(ends=ends,kind=kind,length_ft=b-a,required=kind!='drag' or bool(marks),
                          wall=wall,opening_marks=marks)
    require(set(lines)==set(template['collector_lines']), 'Missing member schedule rows')
    edge = lambda a,b: tuple(sorted((tuple(a),tuple(b))))
    framed = {edge(*r['ends']) for r in lines.values() if r['kind']=='opening'}
    require(framed=={edge(a,b) for hole in holes for a,b in zip(ring(hole),ring(hole)[1:])}, 'Opening frames')
    for mark,o in openings.items():
        if o['length']>=drag:
            intervals = [r['ends'] for r in lines.values() if mark in r['opening_marks']]
            i = int(o['wall'] in 'WE')
            reached = o['start']
            for a,b in sorted(intervals):
                if a[i]<=reached:
                    reached = max(reached,b[i])
            require(reached>=o['end'], 'Gap across opening '+mark)

    # Register targets with algebraic sphere fits, then choose a proper 3D rigid transform.
    targets = csvrows('project/20_survey/*control_points.csv')
    G = np.array([[float(r[d+'_ft']) for d in 'xyz'] for r in targets])
    threshold = float(find(r'intensity above ([\d.]+)',survey))
    radius = float(find(r'([\d.]+) in high-reflectance',survey))/24
    cloud = file('project/40_scan/*.ply')
    head,raw = cloud.split(b'end_header\n',1)
    require(b'binary_little_endian' in head and re.findall(rb'property float (\w+)',head)==
            [b'x',b'y',b'z',b'intensity'], 'Unsupported scan schema')
    points = np.frombuffer(raw,dtype='<f4').reshape(-1,4)
    require(len(points)==int(find(r'element vertex (\d+)',head.decode())), 'Incomplete scan')
    hot = points[points[:,3]>threshold,:3].astype(float)
    centers,sizes = [],[]
    require(3<=len(targets)<=6, 'Scan control count')
    while len(hot):
        mask = np.linalg.norm(hot-hot[0],axis=1)<3*radius
        group,hot = hot[mask],hot[~mask]
        require(len(group)>8 and len(centers)<len(targets), 'Unresolved target cluster')
        H=group-group.mean(axis=0)
        x=np.linalg.lstsq(np.c_[2*H,np.ones(len(H))],(H**2).sum(1),rcond=None)[0]
        require(abs(math.sqrt(x[3]+sum(x[:3]**2))-radius)<.1*radius, 'Sphere radius')
        centers.append(x[:3]+group.mean(axis=0))
        sizes.append(len(group))
    require(len(centers)==len(targets), 'Target count mismatch')
    def align(ids):
        A=np.array([centers[i] for i in ids])
        U,_,V=np.linalg.svd((A-A.mean(0)).T@(G-G.mean(0)))
        U[:,-1]*=np.linalg.det(U@V)
        R=U@V
        offset=G.mean(0)-A.mean(0)@R
        return float(np.linalg.norm(A@R+offset-G)/math.sqrt(len(ids))),R,offset,ids
    best,second,*_=sorted((align(ids) for ids in itertools.permutations(range(len(G)))),key=lambda v:v[0])
    rms,rot,offset,order=best
    require(rms<.025 and second[0]>rms+.05, 'Ambiguous or poor target fit')
    xyz=points[:,:3]@rot+offset
    scan=dict(points=len(points),sphere_counts=[sizes[i] for i in order],control_rms_ft=rms,
              runner_up_rms_ft=second[0],row_vector_rotation=rot.tolist(),offset_ft=offset.tolist(),
              targets={t['target']:centers[k].tolist() for t,k in zip(targets,order)},wall_faces={},openings={})
    errors=[]
    scan["vertical_pitch_ft"]={}
    for wall,w in wall_lines.items():
        i = int(wall in 'WE')
        j = 1-i
        face = w['ends'][0][j]
        mask = abs(xyz[:,j]-face)<.10
        scan['wall_faces'][wall]=float(np.median(xyz[mask,j]))
        s,z = xyz[mask,i],xyz[mask,2]
        heights = np.sort(z)
        rows = np.array([np.median(u) for u in np.split(heights,np.flatnonzero(np.diff(heights)>.10)+1)
                         if len(u)>20])
        pitch = float(np.median(np.diff(rows)))
        scan['vertical_pitch_ft'][wall]=pitch
        for mark,o in openings.items():
            if o['wall']!=wall:
                continue
            bot,hi = o['sill_ft'],o['head_ft']
            strip = np.sort(s[(z>bot+.25*(hi-bot))&(z<hi-.25*(hi-bot))])
            # Choose the nearest gap to the detailed center without using any erected edge.
            gaps = np.flatnonzero(np.diff(strip)>1.)
            center = (o['detailed_start_ft']+o['detailed_end_ft'])/2
            u, = [k for k in gaps if strip[k]<center<strip[k+1]]
            left,right = map(float,strip[u:u+2])
            levels = z[(s>left+.25)&(s<right-.25)]
            # Each transition is bounded by adjacent sampled elevations, not a direct measurement of the edge.
            bins = np.searchsorted((rows[:-1]+rows[1:])/2,levels)
            empty, = [g for g in np.split(np.setdiff1d(np.arange(len(rows)),bins),
                                        np.flatnonzero(np.diff(np.setdiff1d(np.arange(len(rows)),bins))>1)+1)
                      if len(g) and rows[g[0]]<(bot+hi)/2<rows[g[-1]]]
            sill = [float(rows[empty[0]-1]),float(rows[empty[0]])] if empty[0]>0 else [0.,float(rows[0])]
            head = [float(rows[empty[-1]]),float(rows[empty[-1]+1])]
            require(sill[0]<=bot<=sill[1] and head[0]<=hi<=head[1], 'Scan height bracket '+mark)
            delta=max(abs(left-o['start']),abs(right-o['end']))
            scan['openings'][mark]=dict(start=left,end=right,sill_bracket_ft=sill,head_bracket_ft=head,
                                        jamb_residual_ft=delta)
            errors.append(delta)
    scan['max_jamb_error_ft']=max(errors)
    scan['top_p999_ft']=float(np.percentile(xyz[:,2],99.9))
    require(max(errors)<.35 and abs(scan['top_p999_ft']-top)<.35, 'Scan disagrees with reported geometry')
    return dict(width_ft=width,depth_ft=depth,deck_ft=deck,parapet_ft=top-deck,top_ft=top,thickness_in=thick,
                grid=grid,rings_ft=[ring(inner)]+[ring(b) for b in holes],zones=zones,area_sf=areas,net_sf=net,
                lines=lines,wall_lines=wall_lines,openings=openings,changes=changes,panels=panels,
                as_built_piers=piers,segments=segments,scan=scan,sources=sources,mesh_ft=mesh,
                min_drag_opening_ft=drag,nominal_panel_ft=nominal,
                assumptions=['Inside-face control grid sets the roof dimensions. X increases east and Y north.',
                             'Original panel centers and widths come from the erection plan and shop tickets.',
                             'The log fixes jamb positions, corroborated by scan gaps. Internal seams remain inferred.',
                             'Rebuild nominal panels from each pier or louver start, with the residual width last.',
                             'Ground-reaching openings break a segment. Louver bands retain their length and use the solid height fraction to the roof.',
                             'Drag runs crossing a qualifying opening are continuous through any common splice.'])
