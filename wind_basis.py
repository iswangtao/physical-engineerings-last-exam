def design_basis(model, props, design):
    """Describe the adopted wind load path and the signed analysis behind the schedules."""
    from math import isfinite

    r = design['results']
    level = r['level']
    h = model['deck_ft']
    cases = model['scenarios']
    walls = model['wall_lines']
    panels = model['panels']
    asd = props['asd']
    if level != props['report'] or set(walls) != set(r['walls']) or not cases:
        raise ValueError('Check the reporting level and wall results')
    pressure = {float(z): v for z, v in model['pressures_psf'].items()}
    added = sorted(props['added'])
    screen = sorted(props['changed'], key=lambda k: panels[k]['s0'])
    top, = {panels[k]['top'] for k in screen}
    normal, = {v['top'] for k, v in panels.items() if k not in screen}
    side, = {panels[k]['line'] for k in screen}
    left = panels[screen[0]]['s0']
    right = panels[screen[-1]]['s1']
    if top <= normal or walls[side]['normal'][1] >= 0 or any(
            panels[a]['s1'] != panels[b]['s0'] for a, b in zip(screen, screen[1:])):
        raise ValueError('Reconcile the screen limits with the scan report')
    governing = []
    wind = []
    for line in walls:
        forces = [abs(float(f)) for f in r['walls'][line]]
        loads = [abs(s['roof_plf_signed_inward'][line]) for s in cases.values()]
        if len(forces) != len(cases) or not all(map(isfinite, forces + loads)):
            raise ValueError('Incomplete wind envelope on ' + line)
        governing.append(f"| {line} | {list(cases)[forces.index(max(forces))]} |")
        peak = max(loads)
        wind.append(f"{line} {list(cases)[loads.index(peak)]} ({peak:.2f} plf)")
    cuts = []
    for mark in added:
        rec = panels[mark]
        if not rec['openings']:
            raise ValueError('Check added opening on ' + mark)
        gaps = ', '.join(f'{a:g} to {b:g} ft' for a, b in sorted(rec['openings']))
        cuts.append(f"{mark} on line {rec['line']} has a field cut at stations {gaps}.")
        for group, action in (('piers', 'Retain'), ('excluded', 'Omit')):
            for pier in model[group]:
                if pier['panel'] == mark:
                    cuts.append(f"{action} the {pier['width_ft']:g} ft leg at stations "
                                f"{pier['s0_ft']:g} to {pier['s1_ft']:g} ft.")
    if not cuts:
        cuts.append('The opening comparison found no additional field cuts.')
    partial = []
    for zone, (x, y, u, v) in model['zones'].items():
        area = model['area_sf'][zone]
        if area < (u-x)*(v-y) - 1e-5:
            partial.append(f"{zone} ({area:,.0f} sq ft)")
    localized = [z for z, f in props['adjustment'].items() if f != 1]
    torsion, = {s['ASD_factor']/asd for s in cases.values() if s['extra_torsion_kip_ft']}
    if not localized or not partial:
        raise ValueError('Review local framing and roof exclusions')
    frame = props['framing']
    fine = min(props['levels'], key=props['levels'].get)
    alternate = ''
    if 'local_shear' in design and 'local_drift' in design:
        alternate = (f" A separate sensitivity run with local joist spacing in the axial term "
                     f"gave a peak of {design['local_shear']:.2f} plf and support-relative "
                     f"deflection of {design['local_drift']:.4f} in. The schedules use the uniform axial model.")
    steel = props['steel']
    deck = max(design['decks'], key=lambda z: r['zones'][z] / props['decks'][design['decks'][z]]['cap'])
    code = design['decks'][deck]
    ratio, sense, member = max(
        (r[sense][key] / steel[section][limit], sense, key)
        for key, section in design['bars'].items()
        for sense, limit in [('tension', 'ten'), ('compression', 'comp')])
    support = design['panels']
    embeds = sum(rec['embeds'] for rec in support.values())
    tied = sum(rec['tiedown'] for rec in support.values())
    movement = max(float(v) for series in r['drift'] for v in series)
    return f"""# Building A2 roof diaphragm and shear walls

## Wind design basis

| item | value | source |
| --- | --- | --- |
| Kzt | {model['Kzt']:g} | TS-2026-02 §4 |
| Ke | {model['Ke']:.8f} | ALTA-2025-77 §1 and EOR-NDDC-A2-S01 §4.4 |
| q_h_psf | {pressure[h]:.6f} | EOR-NDDC-A2-S01 §4.2 and SR-2026-118 §3 |
| screen_wall_top_ft | {top:g} | SR-2026-118 §5.2 and A-301 Note 2 |
| asbuilt_opening_panel | {', '.join(added) or 'None'} | NDDC-A2 Federated Model, PC-S02 Note 4 and EOR-NDDC-A2-S01 §5.3 |
| asd_combination | {asd:g}W | EOR-NDDC-A2-S01 §3.3 |
| omega_d | {props['omega']:g} | CDS-B36 Note 2 |
| analysis_method | semi-rigid | NDDC-AHJ-014 §3 and EOR-NDDC-A2-S01 §9, DIAPH-MT 1.0 |
| mesh_level | {level} | EOR-NDDC-A2-S01 §9.7 |

## Governing wall reactions at ASD

| line | governing scenario |
| --- | --- |
{chr(10).join(governing)}

Each row identifies the largest absolute in-plane reaction taken out of the diaphragm. The signed pier forces on that line are summed within each scenario before taking the magnitude. The separate envelope of wind delivered **to** the roof normal to each line gives {', '.join(wind)}. Both comparisons use unrounded values across all {len(cases)} cases, with exact ties resolved in §4.5 order.

## Governing documents and wind inputs

Transmittal T-204 establishes EOR-NDDC-A2-S01 Rev 2 as the wind criteria. Rev 0, A-101 Rev A and PC-S02 Rev 1 are superseded. The Hall B study concerns Building A1. The seismic package and out-of-plane panel design are separate from this wind load path.

NDDC-AHJ-014 §§1–4 supersede the preliminary Risk Category II wind basis. Under the Montana adoption of the 2021 IBC and ASCE/SEI 7-16, the accepted Category III speed is {model['speed_mph']:g} mph with Exposure C and Kd = {model['Kd']:g}. TS-2026-02 §§4–5 replace the preliminary unity topographic factor with {model['Kzt']:g} over the full building, at every height and azimuth. For Ke, §4.4 uses the ALTA site benchmark {model['benchmark']} at {model['zg_ft']:,.2f} ft NAVD 88. The finished floor sets the local structural zero only.

## As-built geometry

A-101 Rev C Note 1 identifies the generator-yard notch missing from the original rectangle. The IFC roof boundary and S-201 Rev C govern the mesh. Excluding the yard and the open mechanical well leaves {model['net_sf']:,.0f} sq ft of deck. The clipped zones are {', '.join(partial)}. The model includes the notch collectors and the bars around the well per S-201 Notes 6–8.

PC-S01 carries the typical {normal:g} ft top through the north mechanical yard. The IFC and SR-2026-118 §§3–5 place the solid screen on {side} from x = {left:g} to {right:g} ft, covering panels {', '.join(screen)}. Adopt the measured {top:g} ft top there, {top-h:g} ft above the {h:g} ft deck, consistent with A-301 Note 2 and PC-S02 Note 3. The largest absolute difference between a panel scan median and its IFC top is {model['max_scan_top_discrepancy_ft']:.4f} ft.

The 2024 PC-S01 schedule is a fabrication record. A-301 Note 1 and PC-S02 Rev 2 Note 4 describe fabrication openings only. The IFC governs cuts after erection under §5.3. {' '.join(cuts)} Under §5.4, legs narrower than {model['min_ft']:g} ft carry no in-plane shear. The remaining legs act independently up to the deck. Panel joints transfer no shear and the parapet contributes no pier stiffness.

## Wind pressure and transfer

WT-2026-07 §3 defines the wall reference pressure at the deck. Wall Cp already includes the height profile and the notch suction. The specific parapet rule in §6.3 and EOR §6.1 governs band P. Multiply net GCpn once by the local top pressure, {pressure[normal]:.3f} psf at the typical parapet or {pressure[top]:.3f} psf at the screen. This accounts for both faces. Enclosed-building internal pressures cancel for the lateral system under EOR §4.1.

Wind acts on gross panel area even at openings. The roof takes the patch force times its centroid elevation divided by deck height. Above the deck this ratio exceeds unity, with an opposing base reaction. Azimuths denote wind from clockwise bearings measured from north. Positive patch pressures act inward. For torsion, the line loads take a factor of {torsion:g} before forming the eccentric moment from the along-wind resultant. Tangential nodal forces distribute that moment about the roof area centroid under §6.6.

The velocity pressures and the VE-1 benchmark in §9.8 are at strength level. Building loads, reactions, member forces and displacements use {asd:g}W throughout. Only panel stability adds dead load, using {asd:g}D + {asd:g}W with gross panel weight and the full panel length as the tie-down lever arm.

## Analysis and detailing decisions

The re-entrant plan and screen require the semi-rigid DIAPH-MT 1.0 model under NDDC-AHJ-014 §3. The membrane resolves load sharing among the separate wall lines in place of a tributary or rigid distribution. For smeared axial rigidity, use the typical {frame['north-south']['space']:g} ft north-south joist spacing and {frame['east-west']['space']:g} ft east-west girder spacing from S-201 and SJ-201. The deck adds shear stiffness only.

SJ-201 Note 1 gives different dimensions for joist spacing and deck span. Adopt its {props['ref']:g} ft deck reference span for the ordinary CDS-B36 stiffness. In {', '.join(localized)}, the specific {props['special']:g} ft joist spacing and span on S-201 and SJ-201 Note 2 override the typical note locally. Apply the CDS-B36 Note 4 multiplier of {props['ratio']:g} to G' alone. Retaining uniform smeared frame rigidity through that bay is a modelling assumption.{alternate}

Each spring attaches to the nearest node at the leg midpoint. Half-step ties use the even grid index. Section 11.2.1 refers to §4.5 for station origins, but that section locates the walls without specifying their sense. Stations start at the S-201 chord start and increase east or north. If two adjacent element centres are equally near, use the lower global coordinate.

The {level} mesh has {r['nel']:,} elements at {r['h']:g} ft. The absolute change in the {props['wall']} reaction for {props['case']} from {level} to {fine}, relative to {fine}, is {design['delta']:.3%} against the §9.7 limit of {props['limit']:.1%}. Corner shear peaks are reported separately at each level. The largest support-relative displacement is {movement:.4f} in against the {props['deflection']:g} in OBD-NDDC-A2 §4.4 limit. The largest pier drift is {r['pier']:.4f} in against h/{props['drift_limit']:g} ({12*h/props['drift_limit']:.4f} in).

## Capacity and installed cost

Divide nominal CDS-B36 shear strengths by the ASD safety factor. The span correction leaves strength unchanged. The highest zone demand-to-capacity ratio occurs in {deck}, with {r['zones'][deck]:.2f} plf against {props['decks'][code]['cap']:.2f} plf for {code}. KRS-CH Note 2 gives allowable forces directly. Separate tension and compression checks give the highest ratio on {member} in {sense} ({ratio:.3f}).

KRS-CN §§2–4 apply per panel. E1 counts satisfy the larger of the spacing and shear requirements, subject to the panel minimum. B1 shear capacity uses full panel length. Each required T1 pair constitutes one assembly. The takeoff includes {embeds} E1 embeds and {tied} T1 assemblies. The standard B1 connection is included in the panel price.

The count of distinct deck types is {len(set(design['decks'].values()))} against the OBD-NDDC-A2 §4.6 cap of {props['type_cap']}. The installed deck, steel and connection cost is USD {design['usd']:,.2f} against the §4.7 cap of USD {props['budget']:,.2f}.
"""
