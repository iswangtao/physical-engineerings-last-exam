def design_basis(template,g,t,a,z):
    """Insert the adopted LRFD model and its limits under the issued headings."""
    import re
    text=template.read_text(encoding='utf-8-sig')
    head,*titles=re.split(r'(?m)^(## \d+\. [^\n]+)$',text)
    titles=titles[::2]
    if len(titles)!=9 or '<LRFD or ASD>' not in head or t['format']!='LRFD':
        raise ValueError('Check design basis template and load format')
    out=[head.strip().replace('<LRFD or ASD>',t['format'])]
    key=z['system']
    sys=a['systems'][key]
    w=z['weight']
    r=z['response']
    cases=r['cases']
    e=t['erc']
    h=g['deck_ft']
    detail=z['panel_details']
    n=sum(v['count'] for v in detail.values())
    tickets=sum(v['ticket_count'] for v in detail.values())
    changed=[]
    for tag,v in g['changes'].items():
        x,y=v['detailed']
        u,b=v['erected']
        changed.append(f"- {tag} on {v['wall']} changed from stations {x:g}–{y:g} to {u:g}–{b:g} ft. Adopt {b-u:g} ft clear.")
    form='intermediate' if key=='intermediate_precast' else 'special'
    ref='A.6' if form=='intermediate' else 'A.1 and footnote h'
    joint=' '.join(f"{k} {v[0]} × {v[1]}." for k,v in z['joints'].items())
    if all(nc==0 for mark,nc in z['joints'].values()):
        joint='JC0 denotes isolated panels on all lines. This avoids joint hardware and gives zero vertical shear transfer. Confirm the independent pier details and chord continuity with the precaster.'
    pitch=a['seat']
    seats=' '.join(f"{k} has {len(v['support_ft'])} interior support ends on S-201. Use {z['walls'][k]['wall_anchor']} at {z['walls'][k]['wall_anchor_spacing_ft']:g} ft." for k,v in g['wall_lines'].items())
    rigged=sum(v['weight_lb'] for v in t['rtu'].values() if int(v['phase'])==1 and v['x_ft']<=e['x_ft'])/1000
    governing=[]
    for k,v in detail.items():
        q=z['walls'][k]
        check=v['governing']
        peak=max(cases,key=lambda c:cases[c]['walls'][k])
        governing.append(f"| {k} | {check} | {v['checks'][check]:.3f} | {peak} | {r['walls'][k]:.2f} | "
            f"{r['ties'][k]:.2f} / {q['base_anchor']} | {q['wall_anchor']} at {q['wall_anchor_spacing_ft']:g} ft | "
            f"{q['subdiaphragm_span_ft']:g} × {q['subdiaphragm_depth_ft']:g} |")
    member=max((k for k in r['members'] if k in z['checks']),key=z['checks'].get)
    steel=t['steel'][z['steel'][member]]
    zone=max(z['deck'],key=z['checks'].get)
    moves=[]
    for mass in ('base','future','erection'):
        c=max((k for k,v in t['cases'].items() if v['mass']==mass),key=lambda c:cases[c]['shift'])
        moves.append(f"{mass} {cases[c]['shift']:.3f} in ({c})")
    alternative=[]
    for name,lb in z['lower'].items():
        if name!=key:
            why='exceeds the budget before joint hardware' if lb>t['cap_usd'] else 'is a cost floor only'
            alternative.append(f"The {name.replace('_',' ')} option has a USD {t['rates'][name]:,.0f} per-panel premium. Its USD {lb:,.2f} cost floor at the assumed panel count {why}.")
    out.extend([titles[0],f"""SDC-02 §§1–3 and OBD-CDDC-B §1.4 assign Risk Category {a['category']} for emergency communications, overriding the schematic Category II. Use Ie = {a['ie']:g} and the Montana adoption of the 2024 IBC with ASCE/SEI 7-22. GEO-2026-071 §4 establishes Site Class {a['site_class']}. The earlier Parcel 4B investigation and its 7-16 spectrum concern adjacent ground. T-2026-118 excludes the archived Building A and wind studies.

The matching USGS file `{a['source']}` gives SDS = {a['sds']:g} g and SD1 = {a['sd1']:g} g. The one-second criterion controls SDC {a['sdc']} under §11.6. The period estimate 0.020 h^0.75 gives {a['period']:.4f} s. Under §12.8 the single roof level takes V = Cs W with Cs = {sys['cs']:.5f}.""",
    titles[1],f"""Adopt {form} precast bearing-wall shear walls on the perimeter under SDC-02 §4 and UFC 3-301-01 Table 3-1, row {ref}. The roof height of {h:g} ft is within the {sys['cap_ft']:g} ft limit. R = {sys['R']:g}, Cd = {sys['cd']:g}. Footnote b permits reducing Omega_0 from 2.5 to {sys['omega']:g} for the untopped flexible deck. Apply it to drag struts and specify matching connections. {joint}""",
    titles[2],f"""Use the inside-face control grid in CDDC-SV-2026-041 §3 for the {g['width_ft']:g} by {g['depth_ft']:g} ft plan despite the out-to-out wording on A-101 Rev 3. X runs east and Y north. The scan target fit has RMS error {g['scan']['control_rms_ft']:.5f} ft. A-101 Note 6 and closed RFI-041 give the erected survey and ERL-2026-08 priority over PC-101 and the recorded widths quoted in PR-07. The Rev B ticket in PCS-014 confirms the recast north louver.

{chr(10).join(changed)}

Internal seams remain inferred. Divide each solid run or louver band into nominal {g['nominal_panel_ft']:g} ft panels and a final remainder. Ground openings break the segment. Retain the full louver span and scale bending and shear stiffness by its solid height fraction.""",
    titles[3],f"""SDC-02 §10 and PR-07 require three distributions despite the flexible classification. DAP-2 §3 condenses cracked cantilevers to a common roof displacement. Base moments follow VP-1, panel shear times deck height less the signed top torque. Tie demand adds absolute coupling force to absolute moment divided by 0.8 panel length.

DAP-2 §§4–6 use a {g['mesh_ft']:g} ft membrane grid with openings cut by cell centre and bar lines snapped to the grid, axial bars and tributary-length wall springs. Envelope the flexible beam without torsion, the rigid model with membrane terms scaled by 10^7 and the installed semi-rigid model. After the stiff solve, restore force and moment balance with two rigid translations and one rotation at the supports. This adjustment adds no membrane strain. Use {a['ecc']:.0%} accidental eccentricity, rigid-model Ax and the specified 100/30 combinations with matching mass and eccentricity sign. Peak amplified semi-rigid movements are {', '.join(moves)}. Displacements include Cd/Ie. SDC-02 §7 limits panel-top movement to {a['displacement']:g} in and uses the all-other-structures drift limit of {a['drift_ratio']:.1%} of height. The largest wall drift is {max(r['drift'].values()):.3f} in.

For {' and '.join(e['cases'])}, ERC-07 §§2–4 exclude the unfastened deck and its restraint east of X = {e['x_ft']:g} ft. The flexible check uses a cantilever where only one resisting line remains. Assume no rooftop units installed and apply {e['factor']:g} times permanent seismic loading to the active construction model. An additional check with {rigged:g} kip of first-phase equipment already on the fastened side gives {r['early']['shift']:.3f} in peak movement. The largest ratio across these additional checks is {z['checks']['early installation']:.3f}. Keep this sensitivity separate from the scheduled cases. Provide {e['brace_kip']:g} kip minimum raking braces at {e['spacing_ft']:g} ft maximum until bay fastening and permanent connections are complete per 29 CFR 1926.704(a).""",
    titles[4],f"""M-601 and OBD §2.2 give {w['rtu']:g} kip installed plant and {w['reserve']:g} kip additional future plant. Net deck area is {g['net_sf']:,.0f} sq ft after deducting both roof openings. Gross wall lengths include openings for weight. Initial W = {w['weight']:.2f} kip and V = {w['V']:.2f} kip. With reserved plant, W = {w['weight']+w['reserve']:.2f} kip and V = {(w['weight']+w['reserve'])*sys['cs']:.2f} kip. DAP-2 §5 sends transverse wall inertia into the deck and adds parallel wall inertia directly to its own wall force, shared by resisting length.

Use traditional §§12.10.1 and 12.10.2 for steel deck. Initial X and Y forces are {w['fpx']['X']:.2f} and {w['fpx']['Y']:.2f} kip. Continuous chords enclose the perimeter and both openings. S-201 drag lines bridge wall openings at least {g['min_drag_opening_ft']:g} ft wide. The highest zone ratio is {zone} at {z['checks'][zone]:.3f} using maximum section means. The critical steel estimate is {member}, {r['members'][member]:.2f} kip against {steel['capacity_kip']:.2f} kip. PROC-114 identifies shapes and prices. Gross tension assumes Fy = {steel['assumed_fy_ksi']:g} ksi and phi = {steel['assumed_phi']:g} with approximate section area {steel['area_in2']:.3f} sq in for {steel['shape']}. Grade, compression stability, net section, bracing, splices and connections remain unverified.""",
    titles[5],f"""Following SDC-02 §6 and FEMA P-2192-V1 §7.6.1, the {g['top_ft']:g} ft wall delivers an equivalent height H²/(2h) = {w['trib_ft']:.3f} ft to the roof, including {w['parapet_plf']:.2f} plf from the cantilever. UFC Figure 3-1 measures Lf along the anchored wall. For Lf in feet assume ka = min(2, 1 + Lf/100) and anchorage per foot = max(0.4 SDS ka Ie, 0.2 Ie) times tributary wall weight. The X and Y factors are {w['ka']['X']:g} and {w['ka']['Y']:g}, giving {w['anchor']['X']:.2f} and {w['anchor']['Y']:.2f} plf. S-201 Notes 1 and 4 give a {pitch:g} ft joist module and require anchorage at seats. {seats}

Use continuous ties with trimmers at voids. Start at station zero and repeat up to the last full pitch before the far corner. Include the return in the corner tie detail. Provide blocked seats at strap stations between drawn supports on the north and south edges. Confirm additional blocking, corner resistance in both directions and tie continuity with the frame designer. PROC-114 prices wall length divided by pitch. No separate rate is given for supplemental blocking. Take the tie pitch as span and one mesh row as depth. Verify ka and the subdiaphragm aspect limit against §§12.11.2.1 and 12.11.2.2.1. Full text was unavailable.""",
    titles[6],f"""Each ratio is the largest demand divided by its corresponding limit among RPC-CAT-2026 connection and SDC-02 drift checks. Peak line force cases are listed separately.

| Wall | Governing check | Ratio | Peak force case | Force kip | Tie kip / mark | Anchor | Span × depth ft |
| --- | --- | --- | --- | --- | --- | --- | --- |
{chr(10).join(governing)}""",
    titles[7],f"""PROC-114 installed scope totals USD {z['usd']:,.2f} against USD {t['cap_usd']:,.2f} for {n} inferred panels including USD {n*t['rates'][key]:,.2f} of detailing premium. The alternate count of {tickets} shop tickets gives USD {z['alternate_usd']:,.2f}. The selected scope saves USD {z['strongest']-z['usd']:,.2f} against the initial full-strength deck trial. Reconcile quantities before purchase.""",
    titles[8],f"""UFC Table 3-1 A.7 prohibits ordinary precast. {' '.join(alternative)} Of {z['trials']} layouts, {z['passing']} met the model limits and both budget checks. The selection penalizes ratios above 0.97 and compares costs within this limited search."""])
    return '\n\n'.join(out)+'\n'
