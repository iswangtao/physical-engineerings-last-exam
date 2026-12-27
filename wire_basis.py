def study(files, pdfs, codes):
    """Extract the governing cable study parameters and trace them to project evidence."""
    import calendar, csv, io, math, re, statistics

    def require(ok, why):
        if not ok:
            raise ValueError(why)

    def match(text, pattern):
        hit = re.search(pattern, text, re.I)
        require(hit, 'Missing basis: '+pattern[:75])
        return hit

    def get(text, pattern):
        return match(text,pattern)[1]

    def number(text, pattern):
        token = get(text,pattern).lower().replace(',','')
        words = 'zero one two three four five six seven eight nine ten eleven twelve'.split()
        if token in words:
            return words.index(token)
        x = float(token)
        require(math.isfinite(x),'Nonfinite parameter')
        return int(x) if x.is_integer() else x

    def source(marker, data=pdfs):
        items = [(k,v) for k,v in data.items() if marker in k.lower()
                 and 'supersed' not in k.lower()]
        require(len(items)==1,'Unresolved source: '+marker)
        return items[0]

    def text(marker):
        raw = source(marker)[1]
        return ' '.join(raw.split())

    eds=text('electrical_design_standard')
    geo=text('thermal_resistivity_report')
    memo=text('ambient_temperature')
    utility=text('service_availability')
    power=text('electrical_engineering')
    inside=text('interior_electrical')
    building=text('dod_building_code')
    cable=text('low_voltage_conductors')
    race=text('raceways_and_boxes')
    panel=text('panelboards')
    e=get(eds,r'([A-Z]+-\d+ Rev \d+)\s+1\. Scope')
    g=get(geo,r'([\w-]+) Thermal Resistivity Investigation')
    m=get(memo,r'Coordination memorandum ([\w-]+)')
    u=get(utility,r'([\w-]+-\d+), \d+ [A-Z]+ \d{4}')
    p,i,b=(get(doc,r'(UFC \d+-\d+-\d+)') for doc in (power,inside,building))
    sc,sr,sp=(get(doc,r'Section (\d+ \d+ \d+) -') for doc in (cable,race,panel))
    standard=get(eds,r'code-of-record sheet .*?\(sheet ([\w-]+)\)')
    retired=get(eds,r'This revision supersedes ([A-Z]+-\d+ Rev \d+) in its entirety')
    require(e!=retired and p in eds and i in eds and b in eds,'Conflicting adopted criteria')
    require('most restrictive' in eds.lower() and p in building and 'which cites NFPA 70' in building,
            'Adoption chain')
    keys=('nfpa70_edition','ibc_edition','adopted_by','precedence')
    require(all(codes.get(k) for k in keys) and b in codes['adopted_by']
            and 'most restrictive' in codes['precedence'].lower(), 'Missing adopted editions')
    codes={k:codes[k] for k in keys}

    # Read annual normals, including the intercalary day when published. The
    # station file has no unit line. Check the scale against the HVAC roof row.
    weather,raw=source('daily_normals',files)
    series=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
    require(len(series) in (365,366),'Incomplete climate record')
    expected={f'{month:02d}-{day:02d}' for month in range(1,13)
              for day in range(1,calendar.monthrange(2000 if len(series)==366 else 2001,month)[1]+1)}
    require({r.get('DATE') for r in series}==expected and len({r.get('STATION') for r in series})==1,
            'Calendar gap or mixed stations')
    def normals(col):
        values=[float(r.get('DLY-'+col+'-NORMAL') or 'nan') for r in series]
        require(all(math.isfinite(x) and abs(x)<200 for x in values),'Bad climate normals')
        return values
    avg=statistics.fmean(normals('TAVG'))
    peak=max(normals('TMAX'))
    zones={k:number(memo,pat) for k,pat in {
        'occupied':r'Conditioned occupied spaces.*? (\d+) branch',
        'ceiling':r'Ceiling cavity and return plenum.*? (\d+) branch',
        'mechanical':r'fire pump room (\d+) every circuit',
        'electrical':r'Electrical rooms .*? (\d+) within the room',
        'roof':r'Roof, exterior, at the cable tray (\d+) tray circuits',
        'shop':r'shop, unconditioned (\d+) [\w-]+ branch'
    }.items()}
    zones['floor']=number(inside,r'Do not assume less than [\d.]+ degrees F \(([\d.]+) degrees C\)')
    hot=get(memo,r'feeders entering them: ([\w-]+), the fire pump')
    require('fed from '+hot in memo and 'highest ambient' in memo,'Unresolved mechanical routes')
    zones['hot_tags']=[hot]
    zones['sheets']=re.findall(r'[A-Z]+-\d+',get(memo,r'on sheets (.+?), other than'))
    roof_add=number(eds,r'on the roof, add ([\d.]+) K')
    earth_add=number(eds,r'temperature normals .*? plus ([\d.]+) K')
    require('highest daily normal maximum' in eds and 'annual mean of the daily average' in eds,
            'Unsupported design temperatures')
    scales=[(x,y) for x,y in [(peak,avg),((peak-32)*5/9,(avg-32)*5/9)]
            if math.ceil(x)+roof_add==zones['roof']]
    require(len(scales)==1,'Station units and roof check disagree')
    peak,avg=scales[0]
    outdoor=math.ceil(peak)
    zones['earth']=avg+earth_add
    native=number(geo,r'NATIVE soil is ([\d.]+) K')
    backfill=number(geo,r'stable with moisture content and is ([\d.]+) K')
    concrete=number(geo,r'encasement concrete .*?resistivity of ([\d.]+) K')
    require('earth-portion and mutual-heating' in geo and 'backfill and not the native soil' in geo,
            'Unconfirmed trench backfill')

    limits=match(power,r'feeders and service conductors must be limited to ([\d.]+)% voltage drop and branch circuits must be limited to ([\d.]+)% voltage drop, with no greater than ([\d.]+)% total')
    feeder,branch,total=map(float,limits.groups())
    require('cumulative amount' in power and 'must start at the point of government ownership' in power
            and 'transformer primary and secondary buses match' in power,'Unsupported drop allocation')
    origin=get(utility,r'point of government ownership is the SECONDARY LUG COMPARTMENT of ([\w-]+)')
    start=origin+' secondary lugs'
    article=get(eds,r'BASIS OF THE AMPACITIES\. (NFPA \d+ Article \d+)')
    require('calculated under engineering supervision' in eds.lower() and 'Neher-McGrath' in eds,
            'Unconfirmed engineering method')
    ampacity=article+' engineering supervision: conductor heat balance for raceway and free air, Neher-McGrath for duct banks'
    factor=number(eds,r'load factor of ([\d.]+) percent')
    require(factor==number(power,r'Assume a load factor of ([\d.]+)%'),'Load factor conflict')
    irradiance=number(eds,r', S = ([\d.]+) W/m2')
    ends=number(eds,r'termination allowance of ([\d.]+) feet at each end')
    data=weather.split('/')[-1]
    front=[
        ['outdoor_design_dry_bulb_c',outdoor,'C',data,e+' 5.4, DLY-TMAX-NORMAL'],
        ['roof_ambient_c',zones['roof'],'C',e,'5.4'],
        ['earth_ambient_c',zones['earth'],'C',data,e+' 5.3.2, DLY-TAVG-NORMAL'],
        ['soil_thermal_resistivity_k_m_w',backfill,'K.m/W',g,'2.2'],
        ['encasement_thermal_resistivity_k_m_w',concrete,'K.m/W',g,'2.3'],
        ['solar_irradiance_w_m2',irradiance,'W/m2',e,'5.4'],
        ['load_factor',factor/100,'ratio',e,'5.3'],
        ['termination_allowance_ft',ends,'ft per end',e,'4.2.4'],
        ['vd_start_point',start,'location',u,'Point of government ownership'],
        ['vd_limit_feeder_pct',feeder,'%',p,'3-2.7.1'],
        ['vd_limit_branch_pct',branch,'%',p,'3-2.7.1'],
        ['vd_limit_total_pct',total,'%',p,'3-2.7.1'],
        ['ampacity_basis',ampacity,'method',e,'5.1']]
    params={k:v for k,v,*_ in front}
    sources={k:d+' '+clause for k,v,unit,d,clause in front}
    front.append(['rejected_native_soil_thermal_resistivity_k_m_w',native,'K.m/W',g,'2.1 (not installed)'])

    price_path,price=source('price_list',files)
    price=price.decode('utf-8-sig')
    issue=get(cable,r'basis of design for building wire is (.+?issue [\d-]+)')
    require(issue.split(' Engineering')[0].strip(' ,') in price and 'Equipment grounding conductors count' in price,
            'Conductor price basis')
    terms=match(eds,r'(\d+) degrees C at (\d+) amperes and below, (\d+) degrees C above')
    fire=match(eds,r'(\d+) percent below .*?locked rotor, and not more than (\d+) percent below')
    rules=dict(term_low=int(terms[1]),term_break_a=int(terms[2]),term_high=int(terms[3]),
               fire_start_pct=int(fire[1]),fire_run_pct=int(fire[2]))
    for key,doc,pattern in [
        ('continuous_pct',eds,r'not less than (\d+) percent of the continuous load'),
        ('xfr_loss_pct',power,r'secondary feeders PLUS ([\d.]+)% transformer loss'),
        ('receptacle_pct',power,r'Receptacle Circuits\. .*?must use (\d+)%'),
        ('max_sizes',eds,r'more than (\w+) distinct phase-conductor sizes'),
        ('max_sets',eds,r'not more than (\w+) parallel sets per circuit'),
        ('tc',eds,r'Start from the (\d+) degrees C column'),
        ('rho_i',eds,r'rho_i = ([\d.]+) K'),
        ('rho_pvc',eds,r'rho_pvc = ([\d.]+) K'),
        ('air',eds,r'air space ([\d.]+) K'),
        ('h',eds,r'h = ([\d.]+) W/'),
        ('alpha',eds,r'alpha_s = ([\d.]+),'),
        ('tray_factor',eds,r'k_t = 1 \+ ([\d.]+) \*'),
        ('tray_width_in',race,r'([\d.]+) inch usable width'),
        ('tray_fill_pct',eds,r'not exceed (\d+) percent of the usable tray width'),
        ('cover_in',eds,r'less than (\d+) in of cover over the encasement'),
        ('concrete_in',eds,r'less than (\d+) in of concrete over the ducts'),
        ('fill_pct',eds,r'Conduit fill: not more than (\d+) percent'),
        ('jam_low',eds,r'fall between ([\d.]+) and'),
        ('jam_high',eds,r'fall between [\d.]+ and (\d+\.\d+)'),
        ('discount_pct',price,r'deduct ([\d.]+) percent'),
        ('discount_ft',price,r'reaches ([\d,]+) feet'),
        ('r_temp_c',eds,r'conductor a-c resistance at (\d+) degrees C'),
        ('ambient_base_c',eds,r'Ta\) / \(\d+ - (\d+)\)'),
        ('ccc_base',eds,r'k_g = sqrt\((\d+) / N\)')]:
        rules[key]=number(doc,pattern)
    rules.update(large_above=get(eds,r'larger than #(\d+) AWG across'),
                 parallel_min=get(eds,r'conductors smaller than ([\d/]+) AWG'),
                 feeder_min=get(inside,r'in no case be less than #(\d+) AWG'),
                 aluminum_min=get(inside,r'instead of copper for #(\d+) AWG'))
    require(rules['continuous_pct']==number(eds,r'load alone - (\d+) percent')
            and 'not a floor' in eds.lower() and 'not less than the rating of the branch device' in eds
            and 'ampacity of the main bus' in power and 'Either reading is accepted' in eds,
            'Load basis differs')
    require('increase the equipment grounding conductor in the same circular-mil ratio' in eds
            and 'one duct' in eds and 'every duct carrying load' in eds.lower()
            and 'LOWER' in eds and 'reserved' in race,'Incomplete installation requirements')
    require(all(term in power for term in ('total full load','maximum input current',
            'rated-load current','Hard-Wired Appliance','elevators','fire pump loads')),
            'Missing load classes')
    register=[]
    def log(doc,clause,requirement,value,unit,applies,action='',kind='HARD'):
        register.append([f'R{len(register)+1:03}',doc,clause,requirement,value,unit,kind,applies,
                         action or 'Apply '+str(value)+' '+unit+' to '+applies+'.'])
    def ed(*args):
        log(e,*args)
    def vd(*args):
        log(p,*args)
    def spec(*args):
        log(i,*args)
    r=rules

    log(standard,'Note 1','Adopting document',codes['adopted_by'],'code','all','Use the dated code of record.')
    log(standard,'Note 2','International Building Code',codes['ibc_edition'],'edition','all','Use the adopted IBC edition.')
    log(standard,'Note 3','NFPA 70 National Electrical Code',codes['nfpa70_edition'],'edition','all','Fix the NEC edition at design start.')
    log(b,'1-6.2','NFPA 70 references',p,'UFC','all','Follow the electrical UFC that cites NFPA 70.')
    ed('1.1','Conflicting criteria','most restrictive','rule','all',codes['precedence'])
    ed('1.2','Installation revision',e,'revision','all',retired+' is superseded and does not govern.')
    log(sc,'1.3','Basis of design',issue,'publication','all','Use the specified cable tables exclusively.')
    ed('2.1','Continuous feeder load',r['continuous_pct'],'%','feeders','Also enforce the protective device rating where applicable.')
    ed('2.1','Ordinary branch ampacity','device rating','A','lighting, receptacles and appliances','Size to the branch protective device.')
    ed('2.1.1','Rated load without protective device floor',r['continuous_pct'],'%','motor, HVAC, drive, elevator, fire pump and transformer circuits','Use rated equipment current. Ignore oversized inrush protection as an ampacity floor.')
    vd('3-2.3.3','Service conductor ampacity','main bus ampacity','A','service entrance','The main device can be smaller than the bus. Size to the bus.')
    ed('2.2','Service sizing basis','main bus','rating','service entrance','Use continuous service capacity at the main bus.')
    vd('3-2.3.3','Fire pump demand factor',number(power,r'Assign a .(\d+)%.'),'%','service demand','Exclude pump from diversified demand only.')
    spare=number(power,r'Include this (\d+)% spare capacity')
    vd('3-2.3.3','Future growth',spare,'%','service demand','Allow future capacity once in demand calculations.')
    spec('3-2.1','Spare ampacity',number(inside,r'(\d+)% spare capacity \(ampacity\)'),'%','distribution equipment','Do not duplicate growth in the load analysis.')
    log(sp,'2.6','Released equipment','fixed','ratings','all','Keep bus, device, lug temperature and terminal hardware as procured.')
    ed('3.1','Phase insulation',get(eds,r'single-conductor ([\w-]+),'),'type','all','Use sunlight-resistant wet and dry conductors.')
    ed('3.1','Grounding conductor insulation',get(eds,r'Equipment grounding conductors: ([\w/-]+) copper'),'type','all','Use green insulated copper.')
    spec('3-6.3.1','Minimum conductor size',r['feeder_min'],'AWG','feeders and branches')
    spec('3-6.3.1','Copper required through this size',get(inside,r'Conductors #(\d+) AWG and smaller'),'AWG','small conductors')
    spec('3-6.3.1','Minimum equivalent aluminium conductor',r['aluminum_min'],'AWG','phase conductors','Require equivalent ampacity and listed aluminium terminations.')
    ed('3.2','Equipment grounding material','copper','material','all','Exclude aluminium from equipment grounds.')
    ed('3.3','Terminal conductor limit','listed maximum','size','all','Respect the procured equipment schedule.')
    ed('3.3','Parallel termination count','provided lugs','sets','parallel runs','Do not add terminals.')
    ed('3.4.2','Distinct phase sizes larger than #'+r['large_above']+' AWG',r['max_sizes'],'sizes','whole project')
    ed('3.4.4','Maximum parallel sets',r['max_sets'],'sets','each circuit')
    ed('3.4.4','Minimum parallel size',r['parallel_min'],'AWG','parallel conductors')
    log(sc,'3.1','Matched parallel sets','identical','construction','parallel runs','Match length, material, size, insulation and termination method.')
    ed('4.2.4','Routed length','plan plus riser','ft','all','Measure drawn runs, including vertical segments. Round up after end allowances.')
    ed('4.2.4','Termination allowance',ends,'ft/end','all','Add at each end before rounding.')
    spec('3-6.3.2','Minimum ambient',zones['floor'],'C','raceways','Apply the floor to the hottest space traversed.')
    log(m,'Note 3','Ceiling cavity ambient',zones['ceiling'],'C',', '.join(zones['sheets']),'Include the drive feeder. Mechanical routes take the hotter room value.')
    log(m,'Mechanical room row','Hot-space maximum',zones['mechanical'],'C',hot+' feeders, motor branches and fire pump','Use the highest ambient on the route.')
    log(m,'Shop row','Unconditioned shop ambient',zones['shop'],'C','shop branches')
    ed('5.1','Ampacity basis',ampacity,'method','all','Calculate for actual installation conditions under engineering supervision.')
    ed('5.2','Insulation correction column',r['tc'],'C','raceways','Use the insulation column for corrections and cap by the termination table.')
    ed('5.2','Raceway reference ambient',r['ambient_base_c'],'C','raceways','Use square-root temperature correction.')
    ed('5.2','Current carrying conductor adjustment threshold',r['ccc_base'],'CCC','raceways','Count live conductors per set. Apply the square-root adjustment above the threshold.')
    vd('3-2.3.3','Underground service thermal study','Neher-McGrath','method','service','Use the project thermal model.')
    ed('5.3','Load factor',factor,'%','all ducts','Apply to mutual heating at operating current.')
    for k,label in [('rho_i','Insulation thermal resistivity'),('rho_pvc','Duct wall thermal resistivity'),('air','Duct air resistance')]:
        ed('5.3.1',label,r[k],'K.m/W','duct banks')
    ed('5.3.2','Earth ambient',zones['earth'],'C','duct banks',f'{data} daily mean plus {earth_add} K. Reject partial ground logging.')
    log(g,'2.2','Earth thermal resistivity',backfill,'K.m/W','both banks',f'Use thermal backfill for earth and mutual heating. Native soil {native} K.m/W does not govern.')
    log(g,'2.3','Concrete thermal resistivity',concrete,'K.m/W','encasement')
    ed('5.3.3','Equivalent diameter','equal area','method','duct banks','Use the full concrete envelope.')
    ed('5.3.4','Mutual-heating current','connected amperes per set','A','occupied ducts','Include every loaded duct. Reserved ducts emit no heat.')
    ed('5.4','Outdoor design dry bulb',outdoor,'C','exterior',data+' highest daily normal maximum rounded up in Celsius.')
    ed('5.4','Roof ambient',zones['roof'],'C','roof',f'Add {roof_add} K to the outdoor dry bulb.')
    ed('5.4','Solar irradiance',irradiance,'W/m2','roof tray','Include solar heat in the open tray only.')
    ed('5.4','Film coefficient',r['h'],'W/(m2.K)','roof tray')
    ed('5.4','Solar absorptance',r['alpha'],'ratio','roof tray')
    ed('5.4','Tray grouping coefficient',r['tray_factor'],'per CCC','shared tray','Count all current-carrying conductors in the tray.')
    for level,span in [('term_low','at or below'),('term_high','above')]:
        ed('5.5','Termination cap',r[level],'C',f"devices {span} {r['term_break_a']} A",'Use the lower of this limit and the listed lug rating.')
    ed('5.5','Termination reference column','uncorrected','ampacity','all','Use raceway data for ducts and free-air data for tray at rated termination temperature.')
    ed('5.6','AC resistance temperature',r['r_temp_c'],'C','all','Use the circuit power factor and proper steel or nonmetallic reactance.')
    vd('3-2.7.4.1','Initial voltage','nominal','V','all','Take no tap credit.')
    vd('3-2.7.4.2','Point of government ownership',start,'location','all','Include the service run.')
    log(u,'Ownership paragraph','Utility demarcation',start,'location','service','The utility owns the transformer.')
    for label,value in [('Service and feeder chain',feeder),('Branch',branch),('Combined load path',total)]:
        vd('3-2.7.1',label+' voltage drop limit',value,'%',label,'Track upstream consumption from '+start+'.')
    vd('3-2.7.4.5.3','Voltage drop through transformer',0,'%','low-voltage transformer','Carry primary percentage to secondary. No reset.')
    ed('2.3','Service voltage-drop current','service device rating','A','service','Use the permitted device interpretation for drop only.')
    vd('3-2.7.4.3.1','Nominal device capacity',number(power,r'capacity must be (\d+)% of a circuit breaker'),'%','ordinary feeders')
    vf='3-2.7.4.3.2'
    vd(vf+' a','Secondary drop load','nominal output','kVA','transformers')
    vd(vf+' a','Primary loss increment',r['xfr_loss_pct'],'%','transformers','Add to nominal output on the primary side only.')
    for clause,group,load in [('b','motor','full-load amperes'),('c','air conditioning','nameplate rated load'),
                              ('d','drive','maximum input including losses'),('e','elevator','total FLA')]:
        vd(vf+' '+clause,'Voltage-drop current',load,'A',group+' feeders','Apply branch voltage-drop limits.')
    vd(vf+' b','Fire pump exception','NFPA 70 Article 695','code','fire pump','Apply the equipment limits in place of ordinary drop limits.')
    ed('4.6.3','Locked-rotor voltage drop limit',r['fire_start_pct'],'%','fire pump')
    ed('4.6.3','Rated running voltage drop limit',r['fire_run_pct'],'%','fire pump')
    vd('3-2.7.4.3.3 a','Lighting drop load','total full load','A','lighting')
    vd('3-2.7.4.3.3 b','Receptacle drop load',r['receptacle_pct'],'%','receptacles','Apply to device capacity.')
    vd('3-2.7.4.3.3 d','Hard-wired drop load','connected load','A','appliances')
    ed('5.7','Grounding conductor basis','NFPA 70 Table 250.122','table','every set including service','Size copper ground by the upstream protective device.')
    ed('5.7','Grounding conductor enlargement','phase circular-mil ratio','ratio','voltage-drop upsizing','Use the smallest admissible ampacity-only size as reference.')
    log(sr,'2.1','Interior raceway','rigid steel','type','interior')
    ed('6.1','Minimum raceway','vendor reference trade size','in','interior','Increase when needed for fill or jamming.')
    ed('6.1','Maximum conduit fill',r['fill_pct'],'%','raceways and ducts','Count all conductors including the equipment ground.')
    ed('6.1','Excluded jam ratio',f"{r['jam_low']} to {r['jam_high']}",'ID/OD','three conductors','Exclude the jamming interval.')
    ed('6.2','Concrete above ducts',r['concrete_in'],'in','duct banks')
    ed('6.2','Cover above encasement',r['cover_in'],'in','duct banks')
    log(sr,'3.2','Occupancy','one set per duct','limit','duct banks','Exclude reserved ducts and other systems. Do not add ducts.')
    log(sr,'2.3','Usable tray width',r['tray_width_in'],'in','roof tray')
    ed('6.3.2','Sum of cable outside diameters',r['tray_fill_pct'],'%','roof tray','Use a single layer within the usable width.')
    ed('7.1','Wire schedule','ambient and CCC','fields','all','Report ambient and current-carrying conductor count.')
    ed('7.3','Governing constraint','binding requirement','field','all','Identify the sizing driver by circuit.')
    ed('8','Installed price comparison','minimum cost','USD','package','Carry material and labour separately.','SOFT')
    log(price_path.split('/')[-1],'Campus quantity break','Conductor discount',r['discount_pct'],'%','conductor ledger',
        f"Apply to material and labour at {r['discount_ft']} ft including grounds.")
    return dict(params=params,front=front,register=register,zones=zones,rules=rules,
                codes=codes,sources=sources,transformer_reset=False)
