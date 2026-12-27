def draw_plan(template, path, g, t, design, views):
    """Fill the two template views in model feet. Keep coincident bars on their true axes."""
    import math
    import ezdxf
    from ezdxf import units, zoom
    from ezdxf.enums import TextEntityAlignment as Align

    def require(ok, why):
        if not ok:
            raise ValueError(why)

    def value(v):
        require(isinstance(v, (int, float)) and math.isfinite(v), 'missing or invalid demand')
        return f'{v:.2f}'

    doc = ezdxf.readfile(template)
    m = doc.modelspace()
    title, grid, deck, force = 'TITLE', 'GRID', 'DECK_ZONE', 'WALL_FORCE'
    chord, drag, shear = 'CHORD', 'COLLECTOR', 'DIAPHRAGM_SHEAR'
    palette = {grid: (112, 125, 139), deck: (19, 126, 104), force: (183, 62, 58),
               chord: (38, 96, 165), drag: (181, 98, 14), shear: (12, 122, 133)}
    for name, rgb in palette.items():
        doc.layers.get(name).rgb = rgb
    stubs = list(m)
    require(len(stubs) == 3 and all(e.dxftype() == 'TEXT' and e.dxf.layer == title
            and e.dxf.text.startswith('<') for e in stubs), 'unexpected plan template')
    origins = []
    for token in ('E-W', 'N-S'):
        [location] = [e.dxf.insert.x for e in stubs if token in e.dxf.text]
        origins.append(location)
    for e in stubs:
        m.delete_entity(e)
    doc.units = units.FT
    doc.header['$MEASUREMENT'] = 0
    w, h = g['width_ft'], g['depth_ft']
    pitch = origins[1] - origins[0]
    require(w > 0 and h > 0 and pitch >= w * 1.34, 'template view spacing')
    require(design['design_format'] == t['format'] == 'LRFD', 'expected LRFD')
    scale = w / 240
    H = h / scale
    require(168 <= H <= 195, 'unsupported plan aspect ratio')
    lines = g['lines']
    zones = g['zones']
    selections = design['collector_lines']
    require(set(zones) == set(design['deck_zones']) and set(selections) == set(lines), 'schedule keys')
    openings = [k for k, r in lines.items() if r['kind'] == 'opening']
    require(0 < len(openings) <= 8, 'opening schedule length')
    holes = []
    for ring in g['rings_ft'][1:]:
        xx, yy = zip(*ring)
        require(len(set(xx)) == len(set(yy)) == 2, 'unsupported opening')
        holes.append(tuple(v/scale for v in (min(xx), min(yy), max(xx), max(yy))))

    def point(x, y):
        return (xoff + x*scale, y*scale)

    def line(layer, a, b, lw=18):
        m.add_line(point(*a), point(*b), dxfattribs={'layer': layer, 'lineweight': lw})

    def strip(layer, a, b, width):
        entity = m.add_lwpolyline([point(*a), point(*b)],
            dxfattribs={'layer': layer, 'const_width': width * scale})
        if layer == drag:
            entity.rgb = (237, 155, 53)
        return entity

    def circle(layer, x, y, r):
        m.add_circle(point(x,y), r*scale, dxfattribs={'layer': layer, 'lineweight': 20})

    def label(layer, x, y, text, size=3.0, vertical=False, width=.87):
        require(text and '\n' not in text and '<' not in text, 'invalid plan label')
        obj = m.add_text(text, dxfattribs={'height': size * scale, 'width': width,
                          'layer': layer, 'rotation': 90 if vertical else 0})
        obj.set_placement(point(x, y), align=Align.MIDDLE_CENTER)
        a, b = size*width*len(text)*.52 + 1, size*.82 + .55
        if vertical:
            a, b = b, a
        masks.append((x-a, y-b, x+a, y+b))

    def segment(layer, vertical, coord, lo, hi, cuts):
        def at(p):
            return (coord, p) if vertical else (p, coord)
        pieces = [(lo, hi)]
        for x1,y1,x2,y2 in cuts:
            a,b,c,d = (x1,x2,y1,y2) if vertical else (y1,y2,x1,x2)
            if a <= coord <= b:
                pieces = [(p,q) for l,r in pieces for p,q in ((l,min(r,c)),(max(l,d),r)) if q-p > .1]
        for l,r in pieces:
            if layer == grid:
                while l < r-.1:
                    line(grid, at(l), at(min(l+3, r)), 9)
                    l += 4.5
            else:
                strip(deck, at(l), at(r), .46)

    def arrow(layer, x, y, north, length):
        dx, dy = (0, 1) if north else (1, 0)
        tip = x+length*dx, y+length*dy
        line(layer, (x,y), tip, 35)
        for s in (-1, 1):
            line(layer, tip, (tip[0]-3*dx+s*dy*1.4, tip[1]-3*dy+s*dx*1.4), 35)

    # Interruption of grid and zone rules at openings is independent of the bar schedule.
    for index, direction in enumerate(('X', 'Y')):
        xoff = origins[index]
        masks = []
        view = views[direction]
        require(set(view['zones']) == set(zones) and set(view['walls']) == set(g['wall_lines']),
                'incomplete view')
        axis = 'E-W' if direction == 'X' else 'N-S'
        cut = {True: set(), False: set()}
        for box in zones.values():
            for j,x in enumerate(box):
                cut[j%2 == 0].add(x/scale)
        for vertical in (True, False):
            end = H if vertical else 240
            for c in sorted(cut[vertical]):
                if 0 < c < (240 if vertical else H):
                    segment(deck, vertical, c, 0, end, holes)
        for k, box in zones.items():
            x1,y1,x2,y2 = (p/scale for p in box)
            x = (x1+x2)/2
            # Move the label within its own zone to clear each well and the edge bars.
            candidates = []
            for yy in range(1, 40):
                y = y1+(y2-y1)*yy/40
                if y < max(y1+9, 15) or y > min(y2-9, H-15):
                    continue
                dist = min([min(y-y1,y2-y)] + [max(a-x,x-c,b-y,y-d) for a,b,c,d in holes])
                if dist >= 9 and all(x+21 < a or x-21 > c or y+9 < b or y-9 > d for a,b,c,d in holes):
                    candidates.append((dist, -abs(y-(y1+y2)/2), y))
            require(candidates, 'no room for zone ' + k)
            y = max(candidates)[2]
            mark = design['deck_zones'][k]
            require(mark in t['deck'], 'unknown deck pattern')
            masks.append((x-19, y-7, x+19, y+7))
            label(deck, x, y+3.6, k+'   /   '+mark, 3.7)
            label(shear, x, y-3.5, value(view['zones'][k])+' plf', 3.1)
        for a,b,c,d in holes:
            label(title, (a+c)/2, (b+d)/2, f'VOID    {(c-a)*scale:g} x {(d-b)*scale:g} ft', 2.7)
        ticks = set()
        for kind in ('chord','opening','drag'):
            layer = drag if kind == 'drag' else chord
            for k, row in lines.items():
                if row['kind'] != kind:
                    continue
                mark = selections[k]
                if mark == 'C0':
                    require(not row['required'], 'missing member ' + k)
                    continue
                require(mark in t['steel'], 'unknown steel selection')
                (a,b),(c,d) = [(x/scale,y/scale) for x,y in row['ends']]
                vertical = a == c
                require(vertical != (b == d), 'non-orthogonal member')
                x, y = (a+c)/2, (b+d)/2
                strip(layer, (a,b), (c,d), {'chord':1.85,'opening':.88,'drag':.78}[kind])
                if kind == 'opening':
                    [(x1,y1,x2,y2)] = [o for o in holes if o[0] <= x <= o[2] and o[1] <= y <= o[3]]
                    if vertical:
                        x += 3.5 if x == x1 else -3.5
                    else:
                        y += 3.5 if y == y1 else -3.5
                    label(chord, x, y, k, 2.65, vertical)
                else:
                    dx,dy = g['wall_lines'][row['wall']]['normal']
                    if kind == 'chord' and not vertical:
                        x = a + (min(q for q in cut[True] if q > a) - a)/2
                    offset = -5.6 if kind == 'drag' else 5.6
                    label(layer, x+dx*offset, y+dy*offset, k+'   '+mark+'   '+
                          value(view['members'][k])+' kip', 2.95, vertical)
                    if kind == 'drag':
                        for u,v in ((a,b),(c,d)):
                            if (0 < u < 240 or 0 < v < H) and (u,v) not in ticks:
                                ticks.add((u,v))
                                line(drag, (u-2*dx,v-2*dy), (u+2*dx,v+2*dy), 35)

        for key, wall in g['wall_lines'].items():
            (x,y),(u,v) = wall['ends']
            dx,dy = wall['normal']
            off = 26 if min(dx,dy) < 0 else 16
            label(force, (x+u)/(2*scale)-dx*off, (y+v)/(2*scale)-dy*off,
                  key+'   F_x = '+value(view['walls'][key])+' kip', 3.8, x == u)
        for vertical, coord in ((True,'x'), (False,'y')):
            for key, q in g['grid'][coord].items():
                q /= scale
                p = (q,H+14.5) if vertical else (254.5,q)
                if q not in cut[vertical]:
                    segment(grid, vertical, q, 0, H if vertical else 240, holes+masks)
                circle(grid, *p, 3.8)
                label(grid, *p, key, 3.1)
        for i in range(10):
            if direction == 'X':
                arrow(shear, -33, H*(i+.5)/10, False, 10)
            else:
                arrow(shear, 24*(i+.5), -33, True, 10)
        label(title, 266, H+21, 'N', 3.4)
        arrow(title, 266, H+5, True, 11)
        label(title, 39, H+40, f'0{index+1}    /    {axis} LOADING   (+{direction})', 5.25)
        wpx = design['reported']['wpx_plf'][direction]
        label(shear, 205, H+40, 'w_px = '+value(wpx)+' plf', 5.25)
        line(title, (-39,H+33), (279,H+33), 35)
        line(title, (-39,-38), (279,-38), 35)

        label(chord, 30, -45, 'OPENING CHORDS    /    AXIAL DEMAND', 3.3)
        for i,k in enumerate(openings):
            demand = value(view['members'][k])
            label(chord, -4 + 69*(i//4), -54-7.5*(i%4), k+'   '+selections[k]+'   '+demand+' kip', 2.85)
        line(title, (100,-38), (100,-84))
        label(title, 148, -45, 'PLAN KEY', 3.3)
        for i,(layer,text) in enumerate(((chord,'CH   Edge chord'), (drag,'DR   Collector / drag'),
                                         (deck,'Zone / deck pattern'), (shear,'Unit shear demand'))):
            y = -54-7.5*i
            sample = strip(title,(107,y),(119,y),[1.85,.78,.46,.46][i])
            sample.rgb = (237, 155, 53) if layer == drag else palette[layer]
            label(layer, 154, y, text, 2.8)
        line(title, (194,-38), (194,-84))
        label(title, 236, -45, 'PEAK DEMANDS', 3.3)
        for j,(metric,layer,unit) in enumerate((('zones',shear,'plf'), ('members',chord,'kip'), ('walls',force,'kip'))):
            key, amount = max(view[metric].items(), key=lambda p: abs(p[1]))
            if metric == 'members' and lines[key]['kind'] == 'drag':
                layer = drag
            label(layer, 236, -54-j*7.5, key+'    '+value(abs(amount))+' '+unit, 2.85)
        label(title, 236, -76.5, 'LRFD   /   '+direction+' envelope', 2.65)
        for x in (-39,279):
            line(title, (x,-84),(x,H+48), 35)
        for y in (-84,H+48):
            line(title, (-39,y),(279,y), 35)

    xoff = origins[0]
    right = pitch/scale + 279
    mid = (right-39)/2
    line(title, (-39,-90), (right,-90), 35)
    line(title, (-39,-118), (right,-118), 35)
    for x in (-39, mid-76, right-108, right):
        line(title, (x,-90),(x,-118), 35)
    label(title, (mid-115)/2, -98, t.get('project') or 'Roof diaphragm', 4.2)
    label(title, (mid-115)/2, -109, f'SEISMIC DIAPHRAGM    /    {w:g} x {h:g} ft    /    LRFD', 3.6)
    x = (mid-76+right-108)/2
    label(title, x,-96,'Member forces include applicable collector amplification.', 2.85)
    label(title, x,-104,'Amber stripe on blue shows coincident drag and chord runs.', 2.85)
    label(title, x,-112,'Model units in feet. Arrows show the primary loading axis.', 2.85)
    label(title, right-54, -98, 'SD-01    /    REV 0', 4.5)
    label(title, right-54, -109, 'Initial issue for design review', 2.9)
    low, high = point(-43,-122), point(right+4,H+52)
    m.reset_limits(low, high)
    m.reset_extents((*low,0), (*high,0))
    zoom.window(m,low,high)
    doc.saveas(path)
