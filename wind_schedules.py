"""Lateral load and connection schedules in the issued column order."""


def schedules(model,props,z):
  from collections import Counter
  a={k:[] for k in model['expected_data_rows']}
  result=z['results']
  for k,v in sorted(z['decks'].items()):
    stock=props['decks'][v]
    area=model['area_sf'][k]
    a['DeckZones'].append([k,v,stock['g']*props['adjustment'][k],stock['cap'],area,area*stock['cost']])
  for k,v in z['bars'].items():
    length=model['lines'][k]['length_ft']
    a['ChordSchedule'].append([k,v,length,length*props['steel'][v]['cost']])
  idx=Counter()
  for p in model['piers']:
    mark=p['panel']
    idx[mark]+=1
    rec=model['panels'][mark]
    base=z['panels'][mark]
    a['Piers'].append([mark+'-'+str(idx[mark]),mark,p['line'],p['s0_ft'],p['s1_ft'],p['width_ft'],
          rec['thickness_in'],rec['top'],p['k_kip_per_in'],base['embeds'],'yes' if base['tiedown'] else 'no'])
  for j,(case,loads) in enumerate(model['scenarios'].items()):
    for line,f in result['walls'].items():
      a['ShearWalls'].append([case,line,abs(loads['roof_plf_signed_inward'][line]),abs(float(f[j]))])
      for frac in model['stations']:
        a['Diaphragm'].append([case,line,frac,float(result['stations'][line,frac][j])])
    for k,v in result['bars'].items():a['Chords'].append([case,k,float(v[j])])
    for k,v in zip('XY',result['drift'][:,j]):a['Drift'].append([case,k,float(v)])
  j=list(model['scenarios']).index(props['case'])
  for level,r in z['meshes'].items():
    a['Convergence'].append([level,r['h'],r['nel'],r['peak'],abs(float(r['walls'][props['wall']][j]))])
  a['Cost']=z['cost']
  for k,n in model['expected_data_rows'].items():
    if not a[k] or (n and len(a[k])!=n):raise ValueError('schedule lengths')
  return a


def book_bytes(template,data):
  import io,math,openpyxl
  from openpyxl.styles import Font,PatternFill,Alignment
  from openpyxl.utils import get_column_letter
  w=openpyxl.load_workbook(template,keep_links=False)
  if set(data)!=set(w.sheetnames):raise ValueError('schedule contract')
  w.properties.creator=w.properties.lastModifiedBy=''
  tables={}
  for name,rows in data.items():
    ws=w[name]
    columns=list(next(ws.values))
    seismic=name.isupper()
    if name=='CONSTRAINT REGISTER' and ws.max_row==2 and ws['A2'].value=='<what the requirement is>':
      ws.delete_rows(2)
    if seismic:
      ws.oddHeader.right.text='LRFD   |   &A'
      ws.oddFooter.right.text='&P of &N'
      ws.sheet_properties.pageSetUpPr.autoPageBreaks=False
    if len(columns)!=len(set(columns)) or ws.max_row!=1:raise ValueError('review schedule template')
    lengths=[max(13,len(s)+5) for s in columns]
    ws.freeze_panes='B2'
    ws.sheet_view.showGridLines=False
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.page_setup.orientation='landscape'
    ws.page_setup.fitToWidth=1
    ws.page_setup.fitToHeight=0
    ws.print_title_rows='1:1'
    ws.row_dimensions[1].height=25
    ws.sheet_properties.tabColor='11796D'
    for cell in ws[1]:
      cell.font=Font(name='Calibri',size=11,color='FFFFFF',bold=True)
      cell.fill=PatternFill('solid',fgColor='163146')
      cell.alignment=Alignment(vertical='center',horizontal='center')
    tables[name]=[]
    for i,row in enumerate(rows,2):
      if len(row)!=len(columns):raise ValueError('schedule width')
      tables[name].append(dict(zip(columns,row)))
      ws.append(row)
      ws.row_dimensions[i].height=19
      for j,cell in enumerate(ws[i]):
        value=cell.value
        if isinstance(value,str):
          if value.strip().upper() in ('','TBD','N/A') or cell.data_type!='s':raise ValueError('check text cell')
        elif not isinstance(value,(float,int)) or not math.isfinite(value):raise ValueError('schedule cell')
        elif columns[j].endswith('usd'):cell.number_format='"$"#,##0.00'
        elif isinstance(value,float):cell.number_format='#,##0.0000'
        lengths[j]=min(68,max(lengths[j],len(str(value))+3))
        if i%2==0:cell.fill=PatternFill('solid',fgColor='EBF5F3')
        if name=='Register' or seismic:
          ws.row_dimensions[i].height=48 if name=='CONSTRAINT REGISTER' else 32 if seismic else 44
          cell.alignment=Alignment(wrap_text=True,vertical='center')
    for j,length in enumerate(lengths,1):ws.column_dimensions[get_column_letter(j)].width=length
    ws.auto_filter.ref=ws.dimensions
  b=io.BytesIO()
  w.save(b)
  copy=openpyxl.load_workbook(io.BytesIO(b.getvalue()),read_only=True,data_only=True)
  for key,rows in data.items():
    values=list(copy[key].values)
    if len(values)!=len(rows)+1 or values[0]!=tuple(tables[key][0]):raise ValueError('sheet integrity')
    for sent,got in zip(rows,values[1:]):
      for a,c in zip(sent,got):
        if a!=c and not (isinstance(a,(int,float)) and math.isclose(a,c,abs_tol=1e-10)):
          raise ValueError('cell changed on save')
  copy.close()
  return b.getvalue(),tables
