"""Wind calculations, portrait Letter. Dimensions are points unless otherwise noted."""


def calculations(a,b,z,control,detail):
  import io,math
  import numpy as np
  from reportlab.pdfgen.canvas import Canvas
  from reportlab.lib.colors import HexColor
  from reportlab.lib.utils import simpleSplit
  buf=io.BytesIO()
  c=Canvas(buf,pagesize=(612,792),pageCompression=1,invariant=1)
  c.setTitle('Roof diaphragm and shear wall loads | Wind')
  c.setAuthor('')
  c.setCreator('')
  navy='#153247'
  pine='#08695D'
  slate='#415968'
  pale='#EDF4F5'
  white='#FFFFFF'
  rust='#93401D'
  line='#C1D1D2'
  y=0
  n=0
  h=a['deck_ft']
  rec=z['results']
  cases=list(a['scenarios'])
  walls=list(a['wall_lines'])
  level=rec['level']
  def box(x,y,w,h,col):
    c.setFillColor(HexColor(col))
    c.rect(x,y,w,h,fill=1,stroke=0)
  def label(x,y,s,size=10,bold=False,col=navy,align='left',width=524):
    s=str(s)
    font='Helvetica-Bold' if bold else 'Helvetica'
    size=min(size,width/max(.01,c.stringWidth(s,font,1)))
    if size<6.35 or y<40:raise ValueError('page '+str(n)+' spacing '+s[:32])
    c.setFillColor(HexColor(col))
    c.setFont(font,size)
    dict(left=c.drawString,right=c.drawRightString,center=c.drawCentredString)[align](x,y,s)
  def page(title,ref):
    nonlocal y,n
    if n:c.showPage()
    n+=1
    c.bookmarkPage('p'+str(n))
    c.addOutlineEntry(title,'p'+str(n))
    box(0,744,612,48,navy)
    label(40,762,'NORTHERN DIVIDE'+'    /    ROOF STRUCTURE     +     WIND',10,True,white)
    label(572,762,'ASD     /     '+level,11,True,white,'right')
    label(40,705,title,23,True)
    label(40,684,ref,9,True,pine)
    box(40,55,532,1,line)
    label(40,40,'LATERAL PACKAGE     /     +X EAST     +Y NORTH     /     FT, KIP, IN, PLF, USD',8,True,slate)
    label(572,40,'W   /   %02d'%n,9,True,pine,'right')
    y=661
  def p(s):
    nonlocal y
    for t in simpleSplit(s,'Helvetica',10,530):
      label(40,y,t,10,False,slate,width=532)
      y-=14
    y-=7
  def sec(s):
    nonlocal y
    y-=5
    label(40,y,s,13,True,pine)
    y-=20
  def table(head,rows,weights=None,dy=16,fs=9):
    nonlocal y
    weights=weights or [1]*len(head)
    for j,row in enumerate([head]+rows):
      if len(row)!=len(head):raise ValueError('table column count')
      box(40,y-dy+7,532,dy,navy if not j else pale if j%2 else white)
      x=40
      for i,(s,w) in enumerate(zip(row,weights)):
        width=532*w/sum(weights)
        label(x+6 if i==0 else x+width-6,y-dy/2+4,s,fs,not j or i==0,
              white if not j else navy,'left' if i==0 else 'right',width-12)
        x+=width
      y-=dy
    y-=13

  page('Design basis and acceptance','EOR-NDDC-A2-S01  /  2, 3, 8, 9    +    OBD-NDDC-A2  /  4.4, 4.6, 4.7')
  p('Wind on the precast perimeter goes to the foundations and the roof. The deck carries the roof share in shear. Chords carry edge forces, collectors transfer load at the return and the well, and the wall legs take the diaphragm reactions to ground.')
  peak=max(z['panels'],key=lambda k:z['panels'][k]['util'])
  roof_axis,j=np.unravel_index(rec['drift'].argmax(),rec['drift'].shape)
  zone=max(z['decks'],key=lambda k:rec['zones'][k]/b['decks'][z['decks'][k]]['cap'])
  tasks=[('Relative roof movement',cases[j]+' / '+'XY'[roof_axis],f"{rec['drift'].max():.5f} in",f"{b['deflection']:g} in",'roof'),
         ('Pier drift','Deck level',f"{rec['pier']:.5f} in",f"{12*h/b['drift_limit']:.4f} in",'pier'),
         ('Deck shear',zone,f"{rec['zones'][zone]:.2f} plf",f"{b['decks'][z['decks'][zone]]['cap']:.2f} plf",'deck'),
         ('Tension / compression','Bar envelope',f"{z['checks']['steel']:.4f}",'1.0000','steel'),
         ('Base shear / stability',peak,f"{z['checks']['connection']:.4f}",'1.0000','connection'),
         ('Deck types','Whole roof',len(set(z['decks'].values())),b['type_cap'],'types'),
         ('Installed cost','All trades',f"{z['usd']:,.2f}",f"{b['budget']:,.2f}",'usd')]
  table(['Check','Location','Demand','Limit','D / C'],[[k,m,q,lim,f"{z['checks'][tag]:.4f}"] for k,m,q,lim,tag in tasks],[2.2,1.32,1.24,1.2,.96],22,10)
  sec('Geometry and exposure')
  p(f"Use the 2026 IFC for {a['net_sf']:,.0f} sf of net deck, {len(a['panels'])} panels and {sum(len(v['openings']) for v in a['panels'].values())} openings. S-201 agrees at the return and mechanical well. Median scan offsets from panel tops are at most {a['max_scan_top_discrepancy_ft']:.4f} ft. Apply Exposure C and Risk Category III per the issued criteria and AHJ letter.")
  p(f"The old shop schedule omits the field cut at {', '.join(b['added'])}. Use the taller screen at {', '.join(b['changed'])}. The revised geometry governs both the wind pressure transfer and wall model. The separate design basis records the revision decisions.")
  sec('Controlling response')
  p(f"Available roof movement beyond the governing case is {b['deflection']-rec['drift'].max():.5f} in. Check the support detail and as-built spans before any change. Treating the special bay as locally denser axial framing gives {z['local_drift']:.5f} in and peak deck shear {z['local_shear']:.2f} plf with the same selections and connection quantities.")
  p(f"Project forces use {b['asd']:g}W. Reaction and member envelopes cover all {len(cases)} cases before rounding. Signed loads and reactions are retained for equilibrium. Schedules show absolute values. See the plan for directional envelopes and the schedules for coincident actions.")

  page('Wind pressures and parapet transfer','EOR  /  4, 6    +    WT-2026-07    +    TS-2026-02    +    ALTA-2025-77')
  p(f"V = {a['speed_mph']:g} mph. Kd = {a['Kd']:g}. Kzt = {a['Kzt']:g}. At {a['benchmark']} elevation {a['zg_ft']:,.2f} ft, Ke = exp(-0.0000362 zg) = {a['Ke']:.7f}. Enclosed internal pressure cancels between opposite faces for the lateral system.")
  p('Use Kz = 2.01 [max(z, 15) / 900]^(2/9.5). Strength pressure q = 0.00256 Kz Kzt Kd Ke V^2. Wall Cp uses roof q. Net GCpn uses q at each parapet top and includes both faces.')
  table(['Elevation, ft','Kz','q, psf','Use'],[[f'{f:g}',f'{2.01*(max(f,15)/900)**(2/9.5):.5f}',f'{q:.5f}','Wall' if f==h else 'Parapet / screen'] for f,q in sorted((float(k),v) for k,v in a['pressures_psf'].items())],dy=18)
  mark=a['patches'][0][0]
  length=a['panels'][mark]['s1']-a['panels'][mark]['s0']
  sec(f"Parapet cantilever transfer to the roof deck    /    {mark}    {cases[0]}")
  p(f"Panel length {length:g} ft, support height {h:g} ft. For gross patch area A use P = pA, Rroof = P zc/h and Rbase = P - Rroof. Apply the wind factor once. Positive values act inward. Above the deck the base reaction changes sense.")
  rows=[]
  sums=[0.,0.]
  for _,tag,lo,hi,coef,q in a['patches']:
    ratio=(hi+lo)/(2*h)
    f=q*length*(hi-lo)*a['scenarios'][cases[0]]['ASD_factor']/1000
    sums[0]+=f*ratio
    sums[1]+=f*(1-ratio)
    rows.append([tag,f'{lo:g} - {hi:g}',f'{coef:.4f}',f'{q:.3f}',f'{ratio:.3f}',f'{f*ratio:.4f}',f'{f*(1-ratio):.4f}'])
  table(['Band','z, ft','Coeff.','p, psf','zc / h','Roof, kip','Base, kip'],rows,dy=18)
  p(f"Total ASD reactions for this panel are {sums[0]:.4f} kip at the roof and {sums[1]:.4f} kip at grade. Include door and louver tributaries. Sum all roof reactions on each line and divide by its full length for the distributed load.")
  sec('Resultant and eccentricity')
  p(f"The {a['cp_rows']:,} coefficients cover the wall bands and caps across the study azimuths. Deliver each signed line load along the inward normal with half a segment to each end node. For the principal torsion cases use 75% pressure and add MT = e B |Fwind| with e = +/-0.15 and B across wind.")
  p('About the nodal tributary-area centroid, apply Fi = MT Ai (-yi, xi) / sum(Aj rj^2). Each cell gives a quarter of its area to each corner. These forces sum to zero and add the specified torque.')

  page('Membrane verification and convergence','EOR  /  5.4-5.6, 9.1-9.8    +    SJ-201    +    CDS-B36')
  p('DIAPH-MT 1.0 uses square four-node membranes, two translations per node and 2 by 2 Gauss integration. Keep cells by the position of their centres. Exclude the yard return and the well. Each chord or collector has one axial element per mesh interval.')
  pieces=[]
  for axis,name in zip('XY',('east-west','north-south')):
    f=b['framing'][name]
    pieces.append(f"{axis} {f['mark']} at {f['space']:g} ft with {f['area']:g} sq in gives {b['Es']*f['area']/f['space']:,.0f} kip/ft")
  p(f"EA = Es A / spacing with Es = {b['Es']:,.0f} ksi. "+'. '.join(pieces)+". Deck contributes shear only. Recover Ghat times engineering shear strain at cell centre, with Ghat = 12 G' in kip/ft.")
  sec('VE-1   /   strength level only')
  p('The published rectangular control uses unfactored wind. Compare absolute nodal Y movement here. The project movement check below uses the stiffness-weighted reference instead.')
  table(['Quantity','Published','Computed'],[[s,x,f'{y:.6f}'] for s,x,y in zip(['Elements','Nodes','Applied Y, kip','West reaction, kip','East reaction, kip','Peak shear, plf','Peak bar force, kip','Absolute Y, in'],control['ref'],control['actual'])],[2,1,1],16)
  sec('Mesh convergence')
  k=b['wall']
  j=cases.index(b['case'])
  table(['Level','H, ft','Elements','Nodes','Peak, plf',k+' | '+cases[j]+', kip'],[[l,q['h'],q['nel'],q['nodes'],f"{q['peak']:.3f}",f"{abs(q['walls'][k][j]):.5f}"] for l,q in z['meshes'].items()],dy=17)
  p(f"Change relative to the finest wall reaction is {100*z['delta']:.3f}% against {100*b['limit']:g}%. Use {level} throughout the schedules. The local corner shear grows on refinement. Its peak is reported at each size separately.")
  p(f"Maximum scaled residual over nodal equilibrium, resultant and moment checks is {max(q['closure'] for q in z['meshes'].values()):.2e}. Forces are scaled by total absolute nodal load and moments also by the largest plan coordinate.")

  page('Shear wall loads and diaphragm reactions','EOR  /  3.3, 4.5, 6.4-6.6, 9.4-9.6    +    WT-2026-07')
  p('The upper table gives signed external line loads, positive inward. The lower table gives signed forces taken from the diaphragm by each wall, positive east or north. Compare lines at the same case for equilibrium.')
  table(['Case','From']+walls,[[case,f"{sc['azimuth']:03d} deg"]+[f"{sc['roof_plf_signed_inward'][k]:.2f}" for k in walls] for case,sc in a['scenarios'].items()],dy=16)
  sec('Wall reactions    /    kip')
  table(['Case']+walls,[[case]+[f"{rec['walls'][k][j]:.3f}" for k in walls] for j,case in enumerate(cases)],dy=16)
  p('Line shear equals the signed sum of all spring reactions on that line. Panel joints transmit no shear between panels. The roof line load acts normal to the wall and the wall resists parallel to its length. The two envelopes can therefore have different governing winds.')

  page('Force balance and roof deflection','EOR  /  6.6, 8.2, 8.3, 9.4    +    OBD-NDDC-A2  /  4.4')
  p('Fx and Fy are applied resultants. Rx and Ry sum the signed wall reactions in global axes. MT is the additional torsion in kip-ft. Reactions and forces below are in kip.')
  rows=[]
  for j,(case,sc) in enumerate(a['scenarios'].items()):
    xy=[sum(rec['walls'][k][j] for k,v in a['wall_lines'].items() if v['normal'][i]==0) for i in range(2)]
    rows.append([case]+[f'{v:.3f}' for v in [*sc['force_xy_kip'],*xy,sc['extra_torsion_kip_ft']]])
  table(['Case','Fx','Fy','Rx','Ry','MT'],rows)
  sec('Movement relative to the supporting piers')
  p('For each axis take the stiffness-weighted mean displacement of the springs resisting that axis. Subtract that reference from every nodal displacement, then take the largest absolute difference. The pier check uses the absolute spring displacement.')
  table(['Case','X, in','Y, in','Limit, in','Max / limit'],[[case,*[f'{v:.5f}' for v in rec['drift'][:,j]],f"{b['deflection']:g}",f"{rec['drift'][:,j].max()/b['deflection']:.5f}"] for j,case in enumerate(cases)])
  p(f"Peak pier displacement {rec['pier']:.5f} in against h / {b['drift_limit']:g} = {h*12/b['drift_limit']:.4f} in. No parapet stiffness is credited.")

  page('Diaphragm unit shears','EOR  /  7, 9.6, 11.2.1    +    S-201    +    CDS-B36')
  p(f"Absolute shear at cell centres, enveloped over {len(cases)} ASD wind cases. North is up. Blank areas are outside the diaphragm. Mesh H = {rec['h']:g} ft. Values in the legend are upper band edges in plf.")
  W,H=map(max,zip(*a['rings_ft'][0]))
  scale=min(366/W,240/H)
  y0=y-H*scale
  colors=['#E3F1FA','#B6DDDA','#6DBBBC','#348992','#21506D','#CD6627','#963220']
  qmax=rec['peak']
  for (ix,iy),v in zip(detail['grid'],detail['shear']):
    step=rec['h']*scale
    q=min(len(colors)-1,int((v/qmax)**.65*len(colors)))
    box(42+ix*step,y0+iy*step,step+.12,step+.12,colors[q])
  c.setStrokeColor(HexColor(navy))
  c.setLineWidth(.9)
  for ring in a['rings_ft']:
    for (x1,y1),(x2,y2) in zip(ring,ring[1:]):
      c.line(42+x1*scale,y0+y1*scale,42+x2*scale,y0+y2*scale)
  for i,col in enumerate(colors):
    box(447,y-20-23*i,19,14,col)
    label(475,y-17-23*i,f"{qmax*((i+1)/len(colors))**(1/.65):.1f}",10)
  label(447,y-193,'ASD    /    plf',10,True,pine)
  y=y0-24
  rows=[]
  for k,v in sorted(z['decks'].items()):
    stock=b['decks'][v]
    f=rec['zones'][k]
    rows.append([k,v,cases[rec['zone_case'][k]],f"{stock['g']*b['adjustment'][k]:.2f}",f'{f:.2f}',f"{stock['cap']:.2f}",f"{f/stock['cap']:.4f}"])
  table(['Zone','Deck','Case',"G', kip/in",'Peak','Allow.','D / C'],rows,[.8,1.45,.9,1,1,1,1],16)
  p(f"Allowable shear = nominal / {b['omega']:g}. Use the catalogue {b['ref']:g} ft reference. At {b['special']:g} ft, multiply G' alone by {b['ratio']:g}. Check every occupied cell, including those at collectors and the well.")

  page('Chord forces and collector design','EOR  /  9.3, 10    +    S-201    +    KRS-CH')
  p(f"Each line carries one section over its full length. Bar force N = Es A (u2 - u1) / L along the bar axis. The schedule takes max |N| for each case. Independent signed extremes govern the tension and compression checks. All forces below are in kip.")
  rows=[]
  for k,v in z['bars'].items():
    stock=b['steel'][v]
    t,r=rec['tension'][k],rec['compression'][k]
    rows.append([k,v,cases[rec['bar_case'][k]],f'{t:.2f}',f"{stock['ten']:g}",f'{r:.2f}',f"{stock['comp']:g}",f"{max(t/stock['ten'],r/stock['comp']):.4f}"])
  table(['Line','Section','Peak case','T','T allow.','C','C allow.','D / C'],rows,[.96,1.3,1.07,.8,.95,.8,.95,.91],18)
  sec('Load path and section selection')
  p('Continue the chords along the outside return. The two extension collectors develop the roof shear at the re-entrant corner. The four lines bounding the well bridge the interrupted shear field. Include their axial stiffness in the solution before checking forces.')
  p(f"With the lowest unit-price sections, base shear or overturning reached {z['first']['connection']:.3f} times resistance at {z['panel_limit']}. The initial deck also reached {z['first']['deck']:.3f} times allowable shear. Changing local chord stiffness alters the share of force going into each pier.")
  sec('Selection method')
  p(f"Reassemble the membrane and springs for each change of section or zone. Compare uniform layouts and individual zone replacements, then recheck the connections. Of {z['trials']} layouts, {z['valid']} passed the reporting-mesh checks. Rank by installed cost with a preference for margin near the limits. This is a discrete search with no certificate of global optimality.")
  p(f"First passing uniform design in the search costs USD {z['uniform']:,.2f}. The selected design changes installed cost by USD {z['usd']-z['uniform']:,.2f} against that layout, including the change in panel hardware.")

  panels=list(z['panels'])
  page('Panel stability and installed cost','EOR  /  5    +    KRS-CN  /  2-5    +    OBD-NDDC-A2  /  4.7')
  p(f"Split at each opening. Exclude strips below {a['min_ft']:g} ft and take {len(a['piers'])} active springs. In inches use A = tL, I = tL^3/12 and k = 1 / [h^3/(3 Ec I) + 1.2 h/(G A)]. Ec = {a['Ec_ksi']:g} ksi and G = {a['G_ksi']:g} ksi. Add collocated springs and recover each reaction separately.")
  p(f"Take V as the largest absolute signed sum of leg forces on the panel over all cases. Use equally pitched E1 embeds at half-pitch edge offsets. Count the largest of {b['min_count']}, ceil(length / {b['spacing']:g} ft) and ceil(V / {b['embed']:g} kip). Verify B1 against {b['base']:g} kip/ft over full panel length.")
  p(f"D uses gross area times thickness and {b['concrete']:g} pcf. M = Vh. Gravity resistance Mg = {b['asd']:g} D L / 2. Where M exceeds Mg, provide the T1 pair for either direction and check M against Mg + {b['tie']:g} L. L is the panel length in ft. The pair is billed once.")
  key=z['panel_limit']
  w=z['panels'][key]
  sec('Base connection example    /    '+key+'    '+cases[w['governing']])
  length=a['panels'][key]['s1']-a['panels'][key]['s0']
  p(f"L = {length:g} ft. V = {w['demand']:.3f} kip versus B1 capacity {w['capacity']:.2f} kip. Provide {w['embeds']} E1 embeds for {w['embeds']*b['embed']:.2f} kip. Gross D = {w['weight']:.2f} kip. Compare M = {w['overturn']:.2f} kip-ft with Mg = {b['asd']*w['weight']*length*.5:.2f} kip-ft. Available resistance with selected hardware is {w['resisting']:.2f} kip-ft.")
  sec('Cost reconciliation    /    USD')
  table(['Item','Quantity','Rate','Installed'],[[k,f'{qty:,.2f}',f'{rate:,.2f}',f'{v:,.2f}'] for k,qty,rate,v in z['cost']],[2.75,1,1,1.1],19)
  p(f"Total USD {z['usd']:,.2f}. Balance to the owner cap is USD {b['budget']-z['usd']:,.2f}. E1 and T1 are counted by panel once, even where the pier schedule repeats them. Standard B1 is part of the panel supply.")
  p('Specify primed deck. Field welds are 1/4 in E70XX fillets with visual inspection throughout and magnetic particle inspection of 10% of the E1 welds per KRS-CN section 5.')

  for start in range(0,len(panels),32):
    page('Shear wall connection checks','KRS-CN    /    E1 EMBEDS    +    B1 BASE    +    T1 PAIR')
    p('For the governing panel shear, check the deck and base interfaces in kip. M and resistance R are in kip-ft. A T1 entry of Y specifies a pair. D / C is the larger of V / B1 and M / R.')
    rows=[]
    for key in panels[start:start+32]:
      w=z['panels'][key]
      rows.append([key,cases[w['governing']],f"{w['demand']:.3f}",w['embeds'],f"{w['embeds']*b['embed']:.2f}",
                  f"{w['capacity']:.2f}",f"{w['overturn']:.1f}",f"{w['resisting']:.1f}",
                  'Y' if w['tiedown'] else 'N',f"{w['util']:.4f}"])
    table(['Panel','Case','V','E1 qty','E1 cap','B1','M','R','T1','D / C'],rows,[1.1,1,.95,.95,1,1,1,1.1,.75,1.1],15.6,8.65)

  for start in range(0,len(walls),2):
    page('Wall station shear recovery','EOR  /  9.6, 11.2.1    +    S-201    /    PLF')
    p('Stationing increases from the chord start along global X or Y. Pick the adjacent edge cell by centre distance. Each pair shows the scheduled value first and the other side of an exact tie second. The lower coordinate breaks ties consistently.')
    for key in walls[start:start+2]:
      sec(key+'    /    fraction of wall length from '+str(tuple(a['station_start_ft'][key]))+' ft')
      rows=[]
      for j,case in enumerate(cases):
        rows.append([case]+[f"{rec['stations'][key,f][j]:.2f}   /   {detail['stations'][key,f][j]:.2f}" for f in a['stations']])
      table(['Case']+[f'{f:.2f}' for f in a['stations']],rows,[.7]+[1.4]*len(a['stations']),16)
  c.save()
  return buf.getvalue()
