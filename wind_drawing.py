def draw_plan(template, path, model, results):
    """Plot independent directional ASD envelopes directly from the schedule."""
    import math
    import ezdxf
    from ezdxf.enums import TextEntityAlignment

    d = ezdxf.readfile(str(template))
    m = d.modelspace()
    for e in list(m):
        if e.dxftype() == 'TEXT' and 'REPLACE' in e.dxf.text.upper():
            m.delete_entity(e)
    d.units = 2
    ql, zl, rl, cl, kl, al, gl = (
        'S-DIAP-SHEAR', 'S-DIAP-ZONE', 'S-WALL-REAC', 'S-CHRD', 'S-COLL', 'S-ANNO-TEXT', 'S-GRID')
    for layer, col, lw in [(ql, 141, 35), (zl, 91, 25), (rl, 11, 50), (cl, 31, 60),
                           (kl, 211, 50), (al, 7, 18), (gl, 251, 13)]:
        obj = d.layers.get(layer)
        obj.color, obj.dxf.lineweight = col, lw
    rings, walls, grid = model['rings_ft'], model['wall_lines'], model['grid']
    stations, members = model['stations'], model['lines']
    w, h = [max(c) for c in zip(*rings[0])]
    s = w / 240.  # Nominal drafting widths in text-height units.
    def role(key):
        ends = sorted(map(tuple, members[key]['ends']))
        return cl if any(ends == sorted(map(tuple, r['ends'])) for r in walls.values()) else kl

    shift = w + 90*s
    left, right = -32*s, w+32*s

    def pos(p):
        return p[0]+dx, p[1]

    def line(layer, a, b, color=256):
        m.add_line(pos(a), pos(b), dxfattribs=dict(layer=layer, color=color))

    def text(p, value, height=2.35, rot=0, layer=al, width=0):
        a = dict(layer=al, height=height*s, rotation=rot, color=d.layers.get(layer).color,
                 width=min(.86, width / (len(value)*height) if width else .86))
        m.add_text(value, dxfattribs=a).set_placement(pos(p), align=TextEntityAlignment.MIDDLE_CENTER)

    def circle(layer, p, r):
        m.add_circle(pos(p), s*r, dxfattribs=dict(layer=layer))

    def inside(x, y):
        return sum((b > y) != (v > y) and x < a+(y-b)*(u-a)/(v-b)
                   for ring in rings for (a,b),(u,v) in zip(ring, ring[1:]+ring[:1])) % 2

    def index(name, *keys):
        data = {}
        for row in results[name]:
            key = tuple(row[k] for k in keys)
            if key in data:
                raise ValueError(f'Duplicate {name} {key}')
            data[key] = row
        return data

    deck = index('DeckZones', 'zone_id')
    section = index('ChordSchedule', 'chord_id')
    forces = index('Chords', 'scenario', 'chord_id')
    shear = index('Diaphragm', 'scenario', 'line', 'station_frac')
    loads = index('ShearWalls', 'scenario', 'line')

    # Split at all orthogonal roof turns. Cancel internal tile edges within each zone.
    zones = {}
    for tag, box in model['zones'].items():
        cuts = [sorted({box[i],box[i+2]} | {p[i] for ring in rings for p in ring
                                          if box[i] < p[i] < box[i+2]}) for i in (0,1)]
        edges, slots, area = set(), [], 0.
        for x,u in zip(cuts[0], cuts[0][1:]):
            for y,v in zip(cuts[1], cuts[1][1:]):
                if not inside((x+u)/2, (y+v)/2):
                    continue
                area += (u-x)*(v-y)
                loop = [(x,y),(u,y),(u,v),(x,v),(x,y)]
                for a,b in zip(loop,loop[1:]):
                    if (b,a) in edges:
                        edges.remove((b,a))
                    else:
                        edges.add((a,b))
                for axis, start, end in [('x',x,u), ('y',y,v)]:
                    pts = sorted({start,end} | {j for j in grid[axis].values() if start<j<end})
                    p,q = max(zip(pts,pts[1:]), key=lambda z:z[1]-z[0])
                    if axis=='x':
                        cx, width = (p+q)/2, q-p
                cy = (p+q)/2
                distance = math.hypot(cx-(box[0]+box[2])/2,cy-(box[1]+box[3])/2)
                slots.append((min(width, 1.7*(q-p))-.2*distance, cx, cy))
        if abs(area-model['area_sf'][tag]) > .01 or abs(area-deck[tag,]['area_sf']) > .1:
            raise ValueError(f'Deck area disagrees at {tag}')
        paths = []
        while edges:
            a,b = min(edges)
            poly = [a]
            while True:
                edges.remove((a,b))
                if b == poly[0]:
                    break
                poly.append(b)
                a,b = next(e for e in sorted(edges) if e[0]==b)
            paths.append(poly)
        zones[tag] = paths, max(slots)[1:]

    def peak(source, field, *key):
        values = [(abs(float(source[(c,*key)][field])), c) for c in cases]
        if any(not math.isfinite(v) for v,c in values):
            raise ValueError(f'Bad {field} for {key}')
        return max(values, key=lambda pair:pair[0])

    def fmt(pair, precision=2):
        return f'{pair[0]:.{precision}f}  /  {pair[1]}'

    def rule(y):
        line(al, (left,y*s),(right,y*s),8)

    def row(y, cols, cells, height=2.5):
        for (x,layer), value in zip(cols,cells):
            text((x*s,y*s),value,height,layer=layer)

    qmax = max(abs(float(r['unit_shear_plf'])) for r in shear.values()) or 1.
    n = (len(members)+1)//2
    report = {}
    for k, title in enumerate(('TRANSVERSE   /   Y   /   N-S','LONGITUDINAL   /   X   /   E-W')):
        dx = shift*k
        cases = sorted(c for c,r in model['scenarios'].items()
                       if (-1)**k*math.cos(math.radians(2*r['azimuth'])) >= -1e-8)
        report[title.split()[0]] = cases
        text((w/2,h+48*s),f'{title}     |     ROOF DIAPHRAGM     |     ASD',5.25)
        text((w/2,h+38*s),'WIND CASES     '+'   '.join(cases),3)
        text((w/2,h+30*s),f'LOCAL SW (0,0)    /    +X EAST    +Y NORTH    /    FT    /    MODEL X OFFSET +{dx:g} FT')
        rule(h/s+24)
        text((w+21*s,h+15*s),'N',3)
        line(al,(w+21*s,h-4*s),(w+21*s,h+11*s))
        for a in (-1,1):
            line(al,(w+21*s,h+11*s),(w+(21+2*a)*s,h+5*s))
        for i,axis in enumerate(('x','y')):
            for label, val in grid[axis].items():
                def pt(t):
                    return (t,val) if i else (val,t)
                end = max(a[1-i] for a,b in zip(rings[0],rings[0][1:]+rings[0][:1])
                          if (a[i]-val)*(b[i]-val)<=0 and a[1-i]==b[1-i])
                line(gl,pt(-22*s),pt(-20*s))
                line(gl,pt(0),pt(end))
                circle(gl,pt(-26*s),4)
                text(pt(-26*s),str(label),3)
                text(pt(-34*s),f'{val:g}',2.15)
        for tag, (loops,(x,y)) in zones.items():
            for poly in loops:
                m.add_lwpolyline([pos(p) for p in poly],close=True,dxfattribs={'layer':zl})
            text((x,y+2*s),tag,2.8,layer=zl)
            text((x,y-2*s),str(deck[tag,]['deck_code']),2.1,width=17)
        for ring in rings[1:]:
            x,y = [sorted(set(v)) for v in zip(*ring)]
            text((.75*x[0]+.25*x[-1],.55*y[0]+.45*y[-1]),'OPEN',2.4)
        for ident, member in members.items():
            (x,y),(u,v) = member['ends']
            lay = role(ident)
            line(lay,(x,y),(u,v))
            vertical = x==u
            # Label on the roof side. Move along the member clear of grid lines.
            def at(t, offset):
                return (x+t*(u-x)+vertical*offset*s, y+t*(v-y)+(not vertical)*offset*s)
            candidates = [at(t,b) for t in (.5,.4,.6,.3,.7) for b in (3.5,-3.5)]
            def clear(p):
                return all(abs(a-p[0])>13*s or abs(b-p[1])>7*s for _,(a,b) in zones.values())
            def score(p):
                gap = min([abs(a-p[0]) for a in grid['x'].values()]+[abs(b-p[1]) for b in grid['y'].values()])
                return (inside(*p) or lay==kl, clear(p), gap>=5*s, inside(*p), gap)
            cx,cy = max(candidates,key=score)
            text((cx,cy),ident,2.45,90*vertical,lay)

        data = []
        for wall,r in walls.items():
            (x,y),(u,v) = r['ends']
            nx,ny = r['normal']
            length = math.hypot(u-x,v-y)
            rot = 90*(x==u)
            def wp(t, offset):
                return x+t*(u-x)-nx*offset*s, y+t*(v-y)-ny*offset*s
            qs = [peak(shear,'unit_shear_plf',wall,t) for t in stations]
            prev = None
            for t,(q,case) in zip(stations,qs):
                z = 6.5*q/qmax
                tip = wp(t,z)
                line(ql,wp(t,0),tip)
                circle(ql,tip,.65)
                if prev:
                    line(ql,prev,tip)
                prev = tip
                text(wp(t,z+2.35),f'{q:.1f}',2,rot,ql,8)
            reaction = peak(loads,'reaction_kips',wall)
            load = peak(loads,'line_load_plf',wall)
            def inset(x,y):
                return 0<x<w and 0<y<h
            mid = .5+.14*(inset(x,y)-inset(u,v))
            a = min(.26, 14*s/length)
            line(rl,wp(mid-a,14),wp(mid+a,14))
            for j in (-1,1):
                t = mid+j*a
                for b in (-1,1):
                    line(rl,wp(t,14),wp(t-j*3*s/length,14+b*1.25))
            text(wp(mid,17.6),f'{wall}   R {reaction[0]:.2f} k',2.3,rot,rl,28)
            axis = ('+Y' if v>y else '-Y') if rot else ('+X' if u>x else '-X')
            data.append([wall,axis,*[fmt(q,1) for q in qs],fmt(load,1),fmt(reaction)])

        rule(-40)
        text((w/2,-46*s),'ASD WALL ENVELOPES    /    MAGNITUDE  /  GOVERNING CASE',3.45)
        cols = [(-17,al),(9,al),(46,ql),(94,ql),(142,ql),(190,al),(244,rl)]
        row(-54,cols,['WALL','STA +',*[f'q {t:g}  plf' for t in stations],'ROOF  plf','R  kips'])
        rule(-58)
        for i,values in enumerate(data):
            row(-63-7*i,cols,values)
        y = -61-7*len(data)
        rule(y)
        text((w/2,(y-6)*s),'CHORDS AND COLLECTORS    /    PEAK ASD AXIAL MAGNITUDES',3.25)
        for j in (0,1):
            x = j*154
            cols = [(x-12,al),(x+32,al),(x+85,al)]
            row(y-14,cols,['ID','SECTION','KIPS  /  CASE'])
            for i,key in enumerate(list(members)[j*n:(j+1)*n]):
                cols[0] = (x-12,role(key))
                row(y-21-7*i,cols,[key,str(section[key,]['section_code']),fmt(peak(forces,'force_kips',key))])
        bottom = y-7*n-19
        rule(bottom)
        text((w/2,(bottom-6)*s),'q = UNIT SHEAR (plf) AT WALL FRACTIONS IN STA + DIRECTION. R = WALL REACTION (kips).')
        text((w/2,(bottom-12)*s),'DIAGONALS INCLUDED IN BOTH VIEWS. PEAKS ARE INDEPENDENT. ARROWS SHOW AXIS ONLY.')
    lo, hi = (-44*s,(bottom-21)*s,0),(shift+w+44*s,h+58*s,0)
    m.dxf.extmin, m.dxf.extmax = lo,hi
    d.set_modelspace_vport(height=max(hi[1]-lo[1],(hi[0]-lo[0])*.72),
                           center=((lo[0]+hi[0])/2,(lo[1]+hi[1])/2))
    d.saveas(str(path))
    return report
