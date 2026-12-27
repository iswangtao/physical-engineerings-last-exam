def equipment(path, background=None, frame=None):
  """Read full-view equipment centers in native pixels from a labeled color plan."""
  import importlib.util, io, os, re, stat
  from collections import Counter, defaultdict
  from pathlib import Path
  import numpy as np
  from PIL import Image, ImageFont
  from scipy import ndimage

  def load(path):
    if (not isinstance(path,str) or len(path)>1024 or '\\' in path or
        any(not p.isprintable() or not p or p.startswith('.') for p in path.split('/'))):
      raise ValueError()
    fd=os.open('.',os.O_DIRECTORY|os.O_RDONLY)
    try:
      names=path.split('/')
      for i,name in enumerate(names):
        mode=os.O_NONBLOCK if i+1==len(names) else os.O_DIRECTORY
        child=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|mode,dir_fd=fd)
        os.close(fd)
        fd=child
      st=os.fstat(fd)
      if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or not 0<st.st_size<=12<<20:
        raise ValueError()
      with os.fdopen(fd,'rb',closefd=False) as f:
        raw=f.read((12<<20)+1)
      if len(raw)!=st.st_size:
        raise ValueError()
    finally:
      os.close(fd)
    with Image.open(io.BytesIO(raw),formats=('PNG',)) as im:
      if (min(im.size)<400 or im.width*im.height>36000000 or max(im.size)>36000 or
          im.mode not in ('RGB','RGBA') or getattr(im,'is_animated',False) or
          im.getexif().get(274,1)!=1):
        raise ValueError()
      if im.mode=='RGBA':
        im.paste((255,255,255,255),mask=im.getchannel('A').point(lambda a:255 if a<255 else 0))
      return np.asarray(im.convert('L'))<138,np.asarray(im.convert('RGBA'))

  def screen(path,box,swatches,expected):
    # Recover pale equipment fills. A full legend swatch and its faded counterpart
    # must differ only by mixing with white. Each type must reconcile independently.
    _,canvas=load(path)
    l,t,r,b=box
    if not (0<=l<r<=canvas.shape[1] and 0<=t<b<=canvas.shape[0]):
      return {}
    plane=canvas[t:b,l:r].view(np.uint32)[:,:,0]
    codes,counts=np.unique(plane[::3,::3],return_counts=True)
    def find(rgb,total):
      v=255-np.array(rgb,float)
      if v@v<100 or not 1<=total<=500:return
      matches=[]
      for ix in counts.argsort()[-60:]:
        if counts[ix]<max(40,total*10):continue
        rgb=codes[ix].tobytes()[:3]
        z=255-np.frombuffer(rgb,np.uint8).astype(float)
        tint=z@v/(v@v)
        if not .18<tint<.90 or np.max(np.abs(z-tint*v))>1.6:continue
        mask=plane==codes[ix]
        if mask.mean()>.08:continue
        label,n=ndimage.label(ndimage.maximum_filter(mask,size=6))
        if n>1000:continue
        group=[]
        for y,x in ndimage.find_objects(label):
          dx,dy=x.stop-x.start,y.stop-y.start
          if min(dx,dy)<=10 or not .3<dx/dy<3.4:continue
          if mask[y,x].mean()<.31:continue
          group.append([l+(x.start+x.stop-1)/2,t+(y.start+y.stop-1)/2,dx,dy])
        if len(group)!=total:continue
        sizes=np.array([w*h for _,_,w,h in group])
        if max(sizes)>2.0*min(sizes):continue
        matches.append(dict(rgb=list(rgb),tint=round(float(tint),4),blocks=group))
      return matches[0] if len(matches)==1 else None
    result={k:find(value["rgb"],len(expected[k])) for k,value in swatches.items()}
    if not all(result.values()) or len({tuple(a["rgb"]) for a in result.values()})!=len(result):
      return {}
    return result

  def raster(a):
    h,w=a.shape
    glyph=a[np.ix_(((np.arange(24)+.5)/24*h).astype(int),
                   ((np.arange(20)+.5)/20*w).astype(int))]
    return glyph.astype('f').ravel(),w/h

  def components(ink):
    # Stripe overlap prevents cutting glyphs on a strip boundary.
    for top in range(0,len(ink),320):
      start=max(0,top-1)
      labels,n=ndimage.label(ink[start:top+512],np.ones((3,3)))
      if n>30000:
        raise ValueError()
      for index,(y,x) in enumerate(ndimage.find_objects(labels),1):
        t=start+y.start
        h=y.stop-y.start
        if top<=t<top+320 and 11<=h<=180 and 2<=x.stop-x.start<190:
          yield x.start,t,x.stop,h,*raster(labels[y,x]==index)

  def lettering(ink):
    data=[]
    for entry in components(ink):
      data.append(entry)
      if len(data)>7000:
        raise ValueError()
    if len(data)<60:
      raise ValueError()
    pitch=Counter(d[3] for d in data).most_common(1)[0][0]
    return pitch,data

  def read(data,pitch,bold=False):
    if not data:
      return []
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    folder=Path(importlib.util.find_spec("matplotlib").origin).parent/"mpl-data"/"fonts"/"ttf"
    refs=[]
    for size in (21,25,28,34):
      font=ImageFont.truetype(str(folder/("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")),size)
      for char in alphabet:
        g=font.getmask(char,mode="L")
        a=np.array(g,dtype=np.uint8).reshape(g.size[::-1])>130
        refs.append(raster(a[a.any(1)][:,a.any(0)]))
    bank=np.array([a for a,r in refs])
    letters=np.array([d[4] for d in data])
    ratio=np.array([d[5] for d in data])[:,None]/np.array([r for a,r in refs])
    fit=2*(letters@bank.T)/(letters.sum(1)[:,None]+bank.sum(1))-.15*abs(np.log(ratio))
    tokens=[]
    for (x,y,end,h,a,r),scores in zip(data,fit):
      i=scores.argmax()
      if scores[i]>=.63:
        tokens.append((y+h/2,x,end,alphabet[i%len(alphabet)],float(scores[i]),scores.reshape(-1,len(alphabet)).max(0)))
    rows=[]
    for char in sorted(tokens):
      if not rows or char[0]-rows[-1][0][0]>pitch*(.26 if bold else .15):
        rows.append([])
      rows[-1].append(char)
    lines=[]
    for row in rows:
      prev=None
      for y,x,right,c,q,s in sorted(row,key=lambda d:d[1]):
        if prev is None or x-prev>pitch*2.75:
          lines.append([])
        if not lines[-1] or x-prev>pitch*.34:
          lines[-1].append([])
        lines[-1][-1].append((x,right,round(y),c,q,s))
        prev=right
    return lines

  def text(word):
    return ''.join(t[3] for t in word)

  def wordfit(word,target):
    if len(word)!=len(target):
      return False
    scores=[t[5][ord(c)-65] for t,c in zip(word,target)]
    return min(scores)>.60 and np.mean(scores)>.75 and np.mean([t[4] for t in word])-np.mean(scores)<.065

  def hatch(a):
    k=max(3,round(h*.24))
    def support(b):
      row=b[:-k,:-k]
      return float((row & b[k:,k:]).sum()/max(1,row.sum()))
    vals=[support(a),support(a[:,::-1])]
    if not .08<a.mean()<.62:
      return
    if min(vals)>.38:
      return 'cross'
    if max(vals)>.74 and min(vals)<.28:
      return 'diagonal'

  def swatch(x,y):
    left=max(0,x-11*h)
    top=max(0,y-2*h)
    labels,n=ndimage.label(ink[top:y+2*h,left:x])
    options=[]
    for a,b in ndimage.find_objects(labels):
      w,t=b.stop-b.start,a.stop-a.start
      i,j=left+b.start,top+a.start
      if not (1.5*h<min(w,t) and max(w,t)<7*h and abs(j+t/2-y)<.65*h):
        continue
      area=pixels[j:j+t,i:i+w]
      colors,counts=np.unique(area,return_counts=True)
      fill=colors[counts.argmax()]
      mask=area==fill
      ys,xs=np.nonzero(mask)
      if mask.mean()<.29 or not len(xs):
        continue
      rgb=rgba[j+ys[0],i+xs[0],:3].tolist()
      if max(rgb)-min(rgb)<6:
        continue
      pattern=hatch(ink[j+ys.min():j+ys.max()+1,i+xs.min():i+xs.max()+1])
      if pattern:
        options.append((fill,[i,j,w,t],pattern,rgb))
    if len(options)==1:
      return options[0]

  def candidates(sample):
    fill,(u,v,w,t),pattern,rgb=sample
    same=pixels==fill
    if same.sum()>.08*same.size:
      raise ValueError()
    # Cluster the printed background across intersecting hatch strokes.
    yy,xx=np.nonzero(same)
    s=max(3,h//4)
    grid=np.zeros((1+len(ink)//s,1+ink.shape[1]//s),bool)
    grid[yy//s,xx//s]=True
    cc,n=ndimage.label(ndimage.maximum_filter(grid,3))
    if n>700:
      raise ValueError()
    for a,b in ndimage.find_objects(cc):
      i,j=b.start*s,a.start*s
      yy,xx=np.nonzero(same[j:a.stop*s,i:b.stop*s])
      if len(xx)<h*h*.6:
        continue
      x,y=int(xx.min())+i,int(yy.min())+j
      dx,dy=int(xx.max()-xx.min())+1,int(yy.max()-yy.min())+1
      if u<=x<u+w and v<=y<v+t:
        continue
      if not (1.3*h<=min(dx,dy) and .36<dx/dy<2.8 and max(dx,dy)<15*h):
        continue
      if len(xx)/(dx*dy)<.31 or hatch(ink[y:y+dy,x:x+dx])!=pattern:
        continue
      yield ((2*x+dx-1)/2,(2*y+dy-1)/2,dx,dy)

  def locate(kind,sample,anchors):
    objects=list(candidates(sample))
    if len(objects)>400 or not anchors:
      raise ValueError()
    # A label must be on the same horizontal or vertical axis as its host.
    tagged=set()
    alternatives=[]
    directions=Counter()
    for x,y in anchors:
      costs=[]
      for i,(u,v,w,t) in enumerate(objects):
        dx,dy=abs(x-u),abs(y-v)
        if ((dx<1.1*h and t/2<dy<t/2+5.5*h) or (dy<1.1*h and w/2<dx<w/2+5.5*h)):
          direction=('L' if x<u else 'R') if dx>dy else ('U' if y<v else 'D')
          costs.append((dx+dy,i,direction))
      if costs:
        alternatives.append(costs)
        directions.update(set(d for _,_,d in costs))
    for costs in alternatives:
      if len(costs)>1:
        most=max(directions[d] for _,_,d in costs)
        costs=[(s,i,d) for s,i,d in costs if directions[d]>=most*.7]
      costs.sort()
      if len(costs)==1 or costs[1][0]-costs[0][0]>.5*h:
        tagged.add(costs[0][1])
    if not tagged or len(tagged)!=len(set(anchors)):
      raise ValueError()
    bases=[objects[i] for i in sorted(tagged)]
    xs,ys=zip(*[(p[0],p[1]) for p in bases])
    centers,indirect=[],[]
    for i,(x,y,w,t) in enumerate(objects):
      same=[r for r in bases if abs(w/r[2]-1)<.13 and abs(t/r[3]-1)<.13]
      if not same:
        continue
      if i not in tagged:
        # Accept an obscured label only inside an established array, with
        # independent support from the row and nearby repeated silhouettes.
        if (not min(xs)-h<=x<=max(xs)+h or not min(ys)-h<=y<=max(ys)+h
            or len(same)<4 or not any(abs(r[1]-y)<.45*h for r in same)
            or not any(abs(r[0]-x)<.55*w for r in same)):
          raise ValueError()
        indirect.append([x,y])
      centers.append([x,y])
    if len(indirect)>.24*len(centers):
      raise ValueError()
    return centers,indirect

  try:
    sheet=re.match(r'([A-Za-z]{1,4})-([0-9]{2,5})(?:[_. -]|$)',Path(path).name)
    if not sheet:
      return {}
    code=sheet[1].upper()+'-'+sheet[2]
    ink,rgba=load(path)
    pixels=rgba.view(np.uint32)[:,:,0]
    h,letters=lettering(ink)
    large=read([d for d in letters if d[3]>h*3.5],5*h,True)
    ids=[''.join(map(text,line)) for line in large]
    if ids.count(code.replace('-',''))!=1:
      return {}
    titles=read([d for d in letters if 1.5*h<=d[3]<=h*3.0],2*h,True)
    headings=[''.join(map(text,line)) for line in titles]
    if headings.count('LEGEND')!=1 or headings.count('EQUIPMENTPLAN')!=1:
      return {}
    lines=read([d for d in letters if abs(d[3]-h)<=h*.14],h)
    names={'CRAH':['CRAH','UNIT'],'PDU':['POWER','DISTRIBUTION','UNIT']}
    samples={}
    tags=defaultdict(list)
    for row in lines:
      for kind,words in names.items():
        if len(row)==len(words) and all(wordfit(word,v) for word,v in zip(row,words)):
          left,_,y=row[0][0][:3]
          sample=swatch(left,y)
          if sample:
            if kind in samples:
              return {}
            samples[kind]=sample
        for word,ident in zip(row,row[1:]):
          if wordfit(word,kind) and re.fullmatch('[A-Z]?[0-9]{1,4}',text(ident)):
            tags[kind].append(((word[0][0]+ident[-1][1])/2,word[0][2]))
    if set(samples)!=set(names):
      return {}
    a,b=samples.values()
    if a[0]==b[0] or a[2]==b[2] or max(abs(a[1][k]-b[1][k]) for k in (0,2,3))>.4*h:
      return {}
    out=dict(sheet=code,legend={},indirect={})
    evidence=[]
    for kind in names:
      sample=samples[kind]
      out['legend'][kind]=dict(box=sample[1],rgb=sample[3],pattern=sample[2])
      centers,indirect=locate(kind,sample,tags[kind])
      out[kind]=centers
      out['indirect'][kind]=indirect
      evidence.append(f'{len(centers)} {kind} ({len(centers)-len(indirect)} with nearby tags)')
    out['evidence']=code+' equipment plan. The legend fills and hatches match '+', '.join(evidence)+'. Centers are host pixels only. Check schedule conflicts separately.'
    if background and frame:
      del pixels,rgba,ink
      out["background"]=screen(background,frame,out["legend"],out)
    return out
  except (OSError,ImportError,ValueError,ArithmeticError,TypeError,IndexError,AttributeError):
    return {}
