def study(files, pdfs, tables):
    """Run the supplied radial feeder and symmetrical-fault study methods."""
    import io
    import math
    import re
    import zipfile
    import xml.etree.ElementTree as ET
    from collections import defaultdict

    def check(ok, message):
        if not ok:
            raise ValueError(message)

    def one(values, subject):
        items = list(values)
        check(len(items) == 1, "Expected one " + subject)
        return items[0]

    def grab(pattern, text, subject):
        match = re.search(pattern, text, re.I)
        check(match, "Missing " + subject)
        return match.group(1)

    def norm(s):
        return " ".join(str(s).split())

    def compact(s):
        return re.sub(r"[^a-z0-9]", "", str(s).lower())

    def positive(s):
        x = float(s)
        check(math.isfinite(x) and x > 0, "Invalid design parameter")
        return x

    records = []
    for book in tables.values():
        for sheet in book.values():
            if sheet and [norm(x).lower() for x in sheet[0][:4]] == ["document","revision","date","status"]:
                records.extend((norm(a),norm(b),norm(d)) for a,b,_,d,*_ in sheet[1:]
                               if str(d).lower().startswith("current"))

    def record(title):
        return one((row for row in records if title.lower() in row[0].lower()), title)

    def current(title, sources, suffix):
        name, revision, status = record(title)
        identifier = grab(r"([A-Z0-9.-]+)\s+"+re.escape(title),name,title)
        prefix = compact(identifier)
        path = one((p for p in sources if p.lower().endswith(suffix)
                    and compact(p.split("/")[-1]).startswith(prefix)
                    and compact(revision) in compact(p.split("/")[-1])
                    and "supersed" not in p.lower()), name+" "+revision)
        return identifier+(" "+revision if revision!="-" else ""), sources[path]

    fdoc, fdb = current("Feeder Design Basis", pdfs, ".pdf")
    sdoc, scb = current("Short-Circuit Study Basis", pdfs, ".pdf")
    idoc, ies = current("Installation Electrical Design Standard", pdfs, ".pdf")
    udoc, service = current("Utility Service Letter", pdfs, ".pdf")
    rdoc, race = current("Raceway Data Sheet", pdfs, ".pdf")
    ddoc, drawing = current("Power One-Line Diagram", files, ".dxf")
    ifcfile = grab(r"([^\s]+\.ifc)\b",record("Electrical coordination model")[0],"model name")
    check(ifcfile in files and ifcfile.lower() in fdb.lower(), "IFC revision conflict")
    ftext, stext, itext, utext = map(norm,(fdb,scb,ies,service))
    cdoc = grab(r"conductor data sheet ([A-Z0-9.-]+?)[;, ]", ftext, "conductor sheet")
    conductor = one((v for k,v in pdfs.items() if k.split("/")[-1].upper().startswith(cdoc.upper()+"_")
                     and "supersed" not in k.lower()), cdoc)
    ufc = norm(one((v for k,v in pdfs.items() if "interior_electrical_systems" in k.lower()
                    and "supersed" not in k.lower()), "interior criteria"))
    ufc_doc = grab(r"(UFC\s+[\d-]+)",ufc,"criteria title")+" "+grab(r"(Change \d+)",ufc,"criteria revision")
    check(ufc_doc.split(" Change")[0] in stext,"interrupting criteria conflict")

    # Read the current scope to assign requirements to its actual section numbers.
    def contract(marker):
        raw = one((v for p,v in files.items() if p.lower().endswith(".docx")
                   and marker in p.lower() and "supersed" not in p.lower()), marker)
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                check(z.getinfo("word/document.xml").file_size < 4000000, "Large contract XML")
                body = z.read("word/document.xml")
                check(b"<!DOCTYPE" not in body, "Unexpected contract DTD")
                return norm(" ".join("".join(p.itertext()) for p in ET.fromstring(body).findall(".//{*}p")))
        except (zipfile.BadZipFile,KeyError,ET.ParseError) as exc:
            raise ValueError("Invalid contract document") from exc

    scope = contract("sow_")
    directive = contract("design_directive")
    dnote = grab(r"Design Directive ([\w-]+)",directive,"directive")
    check(udoc in directive and ddoc in directive and sdoc in directive
          and "results" in directive and "superseded" in directive,"service revision not confirmed")
    board, panel, switch = "SWITCHBOARDS","INTERIOR DISTRIBUTION SYSTEM","AUTOMATIC TRANSFER SWITCHES"
    sections = {k:grab(r"(\d\d \d\d \d\d) "+k+r"\b",scope,k)
                for k in (board,panel,switch,"POWER SYSTEM STUDIES")}
    ratings = {k:[] for k in (board,panel,switch)}
    distribution = sections[panel]
    protection = ", ".join(sections.values())
    register, findings = [], []

    # Respect the named table method and decline incompatible study variants.
    check(all(s.lower() in ftext.lower() for s in (
          "sqrt(3) x I x (R x cos(theta) + X x sin(theta)) x L / 1000 / N",
          "4 x A(phase conductor) + 1 x A(equipment grounding conductor)",
          "one size smaller", "75 C ampacity", "Each parallel conductor set occupies one raceway")),
          "Unrecognized feeder method")
    pf = positive(grab(r"power factor is ([\d.]+) lagging", ftext, "power factor"))
    check(pf <= 1, "Invalid power factor")
    fill_limit = positive(grab(r"must not exceed ([\d.]+) percent of the interior",itext,"fill limit"))
    threshold = positive(grab(r"smaller than ([\d.]+) kcmil", itext, "ground sizing"))
    check(threshold == positive(grab(r"smaller than ([\d.]+) kcmil",ftext,"ground sizing")),
          "Grounding rule conflict")
    ordinary = positive(grab(r"([\d.]+) percent maximum for feeders and service",itext,"feeder drop"))
    emergency = positive(grab(r"emergency system to ([\d.]+) percent of nominal",itext,"emergency drop"))
    combined = positive(grab(r"([\d.]+) percent maximum total",itext,"total drop"))
    article = grab(r"as serving NFPA 70 Article (\d+) loads", itext, "emergency article")
    check("alternate (engine-generator)" in itext and "including the primary and secondary" in itext,
          "Undefined emergency circuit boundary")
    feeder_insulation = grab(r"Insulation: feeders ([A-Z0-9/-]+)",itext,"feeder insulation")
    check("Copper conductors only" in itext and feeder_insulation in conductor,"Unconfirmed conductor specification")
    wires, conduits = {}, {}
    for line in conductor.splitlines():
        fields = line.split()
        if len(fields)==6 and re.fullmatch(r"\d+(?:/0)?", fields[0]) and re.fullmatch(r"\d+\.\d+",fields[1]):
            size = fields[0]
            check(size not in wires, "Duplicate conductor")
            wires[size] = tuple(map(positive,fields[1:5]))
    check(len(wires)>1 and all(wires[a][2]<wires[b][2] for a,b in zip(wires,list(wires)[1:])),
          "Invalid size order")
    materials = ("EMT", "RMC", "PVC")
    check(re.search(r"trade size \(in\).*?\(EMT\).*?\(RMC\).*?PVC", norm(race),re.I),"Raceway columns")
    for line in race.splitlines():
        fields = line.replace("not made","-").split()
        if len(fields)==4 and re.fullmatch(r"\d+(?:\.\d+)?", fields[0]):
            conduits[positive(fields[0])] = {m:positive(x) for m,x in zip(materials,fields[1:]) if x!="-"}
    loads = {}
    for line in fdb.splitlines():
        fields = re.split(r"\s{2,}",line.strip())
        if len(fields)!=6 or not fields[3].isdigit():
            continue
        tag, parent, target, voltage, current_a, material = fields
        family = one((code for text,code in (("PVC","PVC"),("rigid metal","RMC"),("electrical metallic","EMT"))
                      if material.startswith(text)), "material for "+tag)
        check(tag not in loads, "Repeated feeder "+tag)
        loads[tag] = (parent,target,int(voltage),positive(current_a),family)
    check(loads,"Missing feeder schedule")
    def cable_name(n,size):
        unit = "AWG" if "/" in size or int(size)<threshold else "kcmil"
        return f"{n} {'set' if n==1 else 'sets'} of {size} {unit} copper conductors"

    # Use DXF text entities, including the functional classification on each ATS block.
    pairs = drawing.decode("utf-8-sig").splitlines()
    text = [norm(v) for k,v in zip(pairs[::2],pairs[1::2]) if k.strip()=="1"]
    check(compact(ddoc.split()[0]) in compact(" ".join(text)) and udoc in " ".join(text),
          "Unconfirmed one-line diagram")
    buses, motors, old, classes, generators = {}, {}, {}, {}, set()
    group = None
    for line in text:
        m = re.fullmatch(r"([\w-]+) (SWITCHBOARD|PANELBOARD|AUTOMATIC TRANSFER SWITCH|ENGINE-GENERATOR)",line)
        if m:
            group,kind = m.groups()
            if kind=="ENGINE-GENERATOR":
                generators.add(group)
                group = None
            else:
                check(group not in buses, "Repeated equipment block")
                buses[group] = ({"SWITCHBOARD":board,"PANELBOARD":panel,"AUTOMATIC TRANSFER SWITCH":switch}[kind],None)
            continue
        if group:
            m = re.match(r"(\d+)Y/\d+\s*V .*?\bBUS\b",line)
            if m:
                buses[group] = (buses[group][0],int(m[1]))
            if "MOTOR LOADS" in line:
                check(group not in motors, "Ambiguous motor FLA at "+group)
                motors[group] = positive(grab(r"TOTAL FLA ([\d.]+) A",line,"motor load"))
            if buses[group][0]==switch and "NFPA 70 ARTICLE" in line:
                classes[group] = grab(r"ARTICLE (\d+)",line,"transfer switch class")
        m = re.match(r"FEEDER ([\w-]+): (?:\((\d+)\) SETS )?4-#([\d/]+) CU",line)
        if m:
            old[m[1]]=(int(m[2] or 1),m[3])
    check(buses and generators and classes and set(classes)=={b for b,(k,v) in buses.items() if k==switch}
          and article in classes.values(), "Incomplete bus inventory")
    normal = {}
    for tag,(parent,target,voltage,amps,material) in loads.items():
        if parent not in generators:
            check(target not in normal,"Non-radial normal network")
            normal[target] = tag
        else:
            check(target in classes, "Unknown alternate source load")
    service_tag = one((tag for tag,(p,*_) in loads.items() if p.lower().startswith("utility")), "service")
    check(set(buses)<=set(normal) and set(old)<=set(loads),"Missing normal feeder")
    def ancestry(node):
        path=[]
        while node in normal:
            tag = normal[node]
            check(tag not in path,"Cycle in feeder table")
            path.append(tag)
            node=loads[tag][0]
        check(path and path[-1]==service_tag,"Isolated feeder")
        return path[::-1]
    paths = {node:ancestry(node) for node in normal}
    urgent = {t for t,(_,target,*_) in loads.items()
              if any(classes.get(loads[p][1])==article for p in paths[target])}

    # Lengths from one Axis curve per conduit segment; avoid double counting the Body.
    model = files[ifcfile].decode("utf-8-sig")
    check(re.findall(r"IFCSIUNIT\(\*,\.LENGTHUNIT\.,(.*?)\);",model)==[".MILLI.,.METRE."],
          "Unsupported model units")
    entities = {i:(kind,args) for i,kind,args in re.findall(r"(?m)^#(\d+)\s*=\s*IFC(\w+)\((.*)\);", model)}
    def refs(s):
        return re.findall(r"#(\d+)",s)
    def entity(i,kind):
        check(i in entities and entities[i][0]==kind,"Expected IFC "+kind)
        return entities[i][1]
    feeders_in_model = re.findall(r"(?m)^#\d+=IFCDISTRIBUTIONSYSTEM\(.*?'Feeder ([\w-]+)',\.ELECTRICAL\.\);",model)
    check(sorted(feeders_in_model)==sorted(loads),"IFC feeder inventory and design table disagree")
    routes = defaultdict(lambda:defaultdict(dict))
    for kind,args in entities.values():
        if kind!="RELDEFINESBYPROPERTIES":continue
        ids=refs(args)
        if not ids or entities.get(ids[-1],("",))[0]!="PROPERTYSET":continue
        pset=entity(ids[-1],"PROPERTYSET")
        if "'Pset_CableCarrierSegmentTypeCommon'" not in pset:continue
        props={}
        for i in refs(pset.split(",(")[-1]):
            m=re.search(r"'(Reference|Status)',\$,Ifc\w+\('([^']+)'\)",entity(i,"PROPERTYSINGLEVALUE"))
            if m:props[m[1]]=m[2]
        tag=props.get("Reference")
        if tag not in loads or props.get("Status")!="NEW":continue
        members=refs(grab(r",\((#[\d,#]+)\),#\d+$",args,"segment membership"))
        for i in members:
            seg=entity(i,"CABLECARRIERSEGMENT")
            m=re.search(r"'-?[\w-]*?"+re.escape(tag)+r"-(\d+)-(\d+)',.*?,#(\d+),'([\d.]+)in',\.CONDUITSEGMENT\.$",seg)
            check(m,"Invalid run reference "+tag)
            run,seq,shape,trade=m.groups()
            reps=refs(entity(shape,"PRODUCTDEFINITIONSHAPE"))
            axis=one((entity(rep,"SHAPEREPRESENTATION") for rep in reps
                      if "'Axis'" in entity(rep,"SHAPEREPRESENTATION")), "axis on "+tag)
            poly=one(refs(axis.split(",(")[-1]), "polyline on "+tag)
            points=[tuple(map(float,entity(j,"CARTESIANPOINT").strip("()").split(",")))
                    for j in refs(entity(poly,"POLYLINE"))]
            check(len(points)>=2 and all(len(p)==3 for p in points), "Invalid axis on "+tag)
            length=sum(math.dist(a,b) for a,b in zip(points,points[1:]))/304.8
            check(int(seq) not in routes[tag][int(run)], "Repeated segment on "+tag)
            routes[tag][int(run)][int(seq)] = positive(length),positive(trade)
    check(set(routes)==set(loads),"Model references disagree with feeder schedule")
    geometry={}
    for tag,runmap in routes.items():
        check(sorted(runmap)==list(range(1,len(runmap)+1)), "Missing parallel run")
        lengths=[]
        for pieces in runmap.values():
            check(sorted(pieces)==list(range(1,len(pieces)+1)), "Missing segment on "+tag)
            lengths.append(sum(a for a,b in pieces.values()))
        trade=one({b for parts in runmap.values() for a,b in parts.values()}, "raceway size on "+tag)
        check(max(lengths)-min(lengths)<1e-4,"Unequal parallel runs on "+tag)
        geometry[tag]=(lengths[0],trade,len(lengths))

    feeders,cables,drops=[],{},{}
    def options(tag,trade):
        _,_,voltage,amps,material=loads[tag]
        length,_,capacity=geometry[tag]
        area=conduits.get(trade,{}).get(material)
        if not area:return []
        possible=[]
        sizes=list(wires)
        for idx,size in enumerate(sizes):
            r,x,wire,limit=wires[size]
            smaller="/" not in size and float(size)>=threshold
            ground=wires[sizes[idx-1]][2] if smaller else wire
            occupied=4*wire+ground
            for sets in range(1,capacity+1):
                z=complex(r,x)*length/1000/sets
                drop=100*math.sqrt(3)*amps*(z.real*pf+z.imag*math.sqrt(1-pf**2))/voltage
                fill=100*occupied/area
                defects=[]
                if sets*limit<amps: defects.append("ampacity")
                if drop>(emergency if tag in urgent else ordinary): defects.append("voltage drop")
                if fill>fill_limit: defects.append("fill")
                possible.append((sets*occupied,sets,size,drop,fill,sets*limit,z,defects))
        return possible

    for tag,(src,target,v,amps,material) in loads.items():
        length,original,count=geometry[tag]
        check(material in conduits.get(original,{}),"Missing original raceway data")
        trials=options(tag,original)
        choice=None
        for trade in sorted(t for t in conduits if t>=original):
            feasible=[o for o in (trials if trade==original else options(tag,trade)) if not o[-1]]
            if feasible:
                choice=min(feasible,key=lambda a:a[:2])
                break
        check(choice is not None,"No compliant conductor for "+tag)
        _,sets,size,drop,fill,ampacity,z,_=choice
        feeders.append([tag,round(length,6),sets,size,trade,round(drop,6),round(fill,6),int(ampacity)])
        cables[tag],drops[tag]=z,drop
        if trade!=original:
            findings.append([ifcfile,"Feeder "+tag,
              f"{tag} has {count} x {original:g} in {material}. No permitted copper sets meet ampacity, voltage drop and fill.",
              f"Increase {tag} to {trade:g} in {material}, the smallest feasible size under {fdoc} paragraph 6. Use {cable_name(sets,size)}, fill {fill:.2f}%."])
        if tag in old:
            n,wire=old[tag]
            prev=next((o for o in trials if (o[1],o[2])==(n,wire)),None)
            check(prev is not None or n>count,"Unknown preliminary wire "+wire)
            fail=prev[-1] if prev else ["available raceway count"]
            if fail:
                findings.append([ddoc,"Feeder "+tag+", general note 3",
                    f"{tag} preliminary selection of {cable_name(n,wire)} fails "+", ".join(fail)+f" at {length:.2f} ft for {amps:g} A.",
                    f"Use {cable_name(sets,size)} in {trade:g} in {material}, {ampacity:g} A, {drop:.3f}% drop, {fill:.2f}% fill."])
    totals=[]
    for path in paths.values():
        totals.append(sum(drops[j] for j in path))
        for alt,(src,target,*_) in loads.items():
            if src in generators and normal[target] in path:
                totals.append(drops[alt]+sum(drops[j] for j in path[path.index(normal[target])+1:]))
    check(max(totals)<combined,"Feeder path exhausts total voltage-drop allowance")

    check("three-phase bolted fault" in stext and "square of the voltage ratio" in stext
          and "generator is not a fault source" in stext and "Series ratings are not permitted" in stext,
          "Unrecognized short-circuit method")
    prefault = positive(grab(r"([\d.]+) per-unit prefault voltage",stext,"prefault voltage"))
    primary = re.search(r"transformer primary ([\d.]+) MVA, X/R = ([\d.]+)",utext)
    nameplate = re.search(r"([\d.]+) kVA, (\d+)Y/\d+ V secondary",utext)
    leakage = re.search(r"Transformer impedance Z = ([\d.]+) %, X/R = ([\d.]+)",utext)
    check(primary and nameplate and leakage, "Utility short-circuit data")
    fault_mva, source_ratio = map(positive,primary.groups())
    service_kva, service_v = map(positive,nameplate.groups())
    pct, service_ratio = map(positive,leakage.groups())
    check(loads[service_tag][2]==service_v,"Conflicting secondary voltage")
    transformer = {}
    for line in scb.splitlines():
        cols=line.split()
        if len(cols)>=4 and cols[0] in normal and cols[0] not in buses and re.fullmatch(r"[\d.]+",cols[1]):
            check(cols[0] not in transformer,"Repeated transformer")
            transformer[cols[0]]=tuple(map(positive,cols[1:4]))
    check(set(transformer)==set(normal)-set(buses),"Missing transformer impedance")
    std = {int(v):sorted(set(map(int,levels.split(",")))) for v,levels in
           re.findall(r"(\d+) V equipment (\d+(?:,\s*\d+)*)",stext)}
    floor = re.search(r"less than (\d+) kA symmetrical interrupting rating for voltages (\d+)V and below and (\d+) kA symmetrical interrupting rating for (\d+)V",ufc)
    check(floor and std, "Interrupting rating floors or standard ratings missing")
    low,below,high,above=map(int,floor.groups())
    mult = positive(grab(r"Add ([\d.]+) times the full-load",stext,"motor multiplier"))
    include = int(grab(r"motors connected at a (\d+) V bus",stext,"motor voltage"))
    omit = int(grab(r"Motor loads at (\d+) V are neglected",stext,"excluded motor voltage"))
    check(motors and all(b in buses for b in motors), "Missing motor data")
    check(len(motors)==sum("MOTOR LOADS" in line for line in text),"Unassigned motor FLA")
    check(all(buses[k][1] in (include,omit) for k in motors),"Unknown motor distribution voltage")
    for tag, (src,dest,v,amps,material) in loads.items():
        if src in generators:
            check(any(line.startswith("FEEDER "+tag+":") and " TO "+dest+" " in line
                      and "ARTICLE "+classes[dest] in line for line in text),"Unconfirmed alternate "+tag)
    panel_doc = [v for path,v in tables.items() if "panelboard_schedules" in path.lower()
                 and "supersed" not in path.lower()]
    if panel_doc:
        panels=one(panel_doc,"current panelboard schedule")
        for bus, (kind,voltage) in buses.items():
            if kind!=panel:continue
            sheet=panels.get(bus,[])
            check(len(sheet)>=2 and len(sheet[0])>=12 and len(sheet[1])>=2,"Incomplete panel schedule "+bus)
            source,_,_,load,_=loads[normal[bus]]
            # Some schedules name the upstream primary panel, omitting the intervening transformer.
            accepted={source}
            if source in transformer:
                accepted.add(loads[normal[source]][0])
            check(sheet[0][1]==bus and sheet[0][11] in accepted and positive(sheet[1][1])==load,
                  "Inconsistent panel load or source at "+bus)
    def impedance(mag,ratio):
        return mag*complex(1,ratio)/math.hypot(1,ratio)

    # Use a common one-VA base. Divide series ohms by each segment voltage
    # squared before summing; reconstruct ohms on the target side only once.
    grid = impedance(1/(fault_mva*1e6),source_ratio)
    grid += impedance(pct/100/(service_kva*1000),service_ratio)
    fault_rows = []
    for bus,(kind,volts) in buses.items():
        check(volts in std and volts in (include,omit) and (volts<=below or volts==above),
              "Unsupported bus voltage "+bus)
        zpu=grid
        v=service_v
        for tag in paths[bus]:
            source,target,nominal,*_=loads[tag]
            if source in transformer:
                kva,z_pct,xr=transformer[source]
                zpu+=impedance(z_pct/100/(1000*kva),xr)
                v=nominal
            check(v==nominal,"Unexpected voltage change on "+tag)
            zpu+=cables[tag]/v**2
        check(v==volts,"One-line voltage does not match "+bus)
        motor=0
        if volts==include:
            motor=mult*sum(a for dest,a in motors.items()
                           if buses[dest][1]==include and normal[bus] in paths[dest])
        fault=(prefault/(math.sqrt(3)*volts*abs(zpu))+motor)/1000
        minimum=max(low if volts<=below else high, fault)
        rating=next((r for r in std[volts] if r>=minimum),None)
        check(rating is not None,"Fault exceeds available ratings at "+bus)
        fault_rows.append([bus,volts,round(fault,6),rating])
        term={switch:"automatic transfer switch",board:"switchboard",panel:"panelboard"}[kind]
        requirement=("withstand and closing rating" if kind==switch else "short-circuit current rating")
        ratings[kind].append(f"Provide {term} {bus} with a minimum {requirement} of {rating} kA rms symmetrical at {volts} V.")
        register.append([sdoc,"paragraphs 2-4 and Table 1, "+bus,
                         f"Minimum {term} {requirement} at {volts} V for {fault:.4f} kA available",
                         f"{bus} {rating} kA rms symmetrical",sections[kind]])
    for k in (board,panel):
        ratings[k].append("Provide fully rated circuit breakers. Series-rated combinations are prohibited.")
    budget=combined-max(totals)
    findings.append([sdoc,"Table 2, preliminary short-circuit results",
                     "Preliminary currents and ratings use superseded utility data.",
                     f"Retain the study method and recalculate each bus with {udoc}, {service_kva:g} kVA, {pct:g}% impedance and the final conductor schedule per {dnote}."])
    for bus,current_a in motors.items():
        register.append([ddoc,bus+" motor loads","Motor FLA used for upstream fault contribution",
                         f"{current_a:g} A at {bus}",protection])
    register.extend([
        [idoc,"4.1 and 4.2","Feeder conductors and insulation",f"Copper, {feeder_insulation}",distribution],
        [idoc,"4.6","Maximum occupied area, one set per raceway",
         f"{fill_limit:g}%, full neutral, same size ground below {threshold:g} kcmil and one size smaller otherwise",distribution],
        [idoc,"4.7","Maximum service and normal feeder voltage drop",f"{ordinary:g}%",distribution],
        [idoc,"4.7",f"Article {article} normal, alternate and downstream emergency feeders",
         f"{emergency:g}% maximum on "+", ".join(sorted(urgent)),distribution],
        [idoc,"4.7","Combined voltage drop through furthest outlet",
         f"{combined:g}% maximum. Modeled feeders use up to {max(totals):.4f}%, leaving at least {budget:.4f} percentage points for branch verification.",distribution],
        [fdoc,"Table 1 and paragraphs 2-6","Developed one-way route, ampacity, fill and line-to-line drop",
         f"75 C, {pf:g} lagging, one set per occupied raceway. Select minimum total insulated area in the modeled or first feasible trade size.",distribution],
        [cdoc,"columns 2-5","Conductor impedance, fill and ampacity","75 C copper R and X per 1000 ft, overall area, 75 C ampacity",distribution],
        [rdoc,"interior area table","Fill denominator","Interior area by material and trade size in square inches",distribution],
        [ddoc,"general notes 2 and 3","Design schedule supersedes preliminary wire selections",
         "Use coordinated centerline lengths, including rises and drops",distribution],
        [ifcfile,"Reference and Axis of new conduit segments","Developed lengths and parallel raceway count",
         f"{len(feeders)} feeder routes. See Feeders for adopted trade sizes.",distribution],
        [udoc,"service transformer and impedance rows","Utility service transformer data",
         f"{service_kva:g} kVA, {service_v:g} V secondary, Z {pct:g}%, X/R {service_ratio:g}",protection],
        [udoc,"available three-phase fault row","Primary fault source",
         f"{fault_mva:g} MVA, X/R {source_ratio:g}",protection],
        [dnote,"paragraphs 1 and 2","Update fault-dependent ratings",
         f"{udoc} governs. Retain {sdoc} method only.",protection],
        [sdoc,"paragraphs 2-4","Symmetrical bolted fault with utility supply",
         f"{prefault:g} pu, add {mult:g} times downstream motor FLA at {include} V, no generator contribution. Round up to the next listed rating.",protection],
        [ufc_doc,"3-2","Minimum symmetrical breaker interrupting ratings",
         f"{low} kA through {below} V and {high} kA at {above} V, no series rating",protection],
    ])
    return dict(Feeders=feeders,ShortCircuit=fault_rows,Findings=findings,Register=register,ratings=ratings)
