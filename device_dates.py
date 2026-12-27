def revisions(path):
  """Read dated records directly above the ISSUE / REVISION header."""
  import io,os,stat,importlib.util
  from datetime import date
  from pathlib import Path
  import numpy as np
  from PIL import Image,ImageFont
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
    with Image.open(io.BytesIO(raw),formats=('PNG','JPEG')) as im:
      if (min(im.size)<400 or im.width*im.height>36000000 or max(im.size)>36000 or
          im.mode not in ('RGB','RGBA','L') or getattr(im,'is_animated',False) or
          im.getexif().get(274,1)!=1):
        raise ValueError()
      layer=im.convert('L')
      if im.mode=='RGBA':
        layer.paste(255,mask=im.getchannel('A').point(lambda a:255 if a<201 else 0))
      return np.asarray(layer)<138


  def spans(values):
    return np.flatnonzero(np.diff(np.r_[False,values,False])).reshape(-1,2)

  def glyph(b):
    mask=b[b.any(1)][:,b.any(0)]
    h,w=mask.shape
    if not w or not h: raise ValueError()
    return mask[np.ix_(((np.arange(30)+.5)*h/30).astype(int),
                       ((np.arange(24)+.5)*w/24).astype(int))].astype('f').ravel(),w/h

  def templates():
    folder=Path(importlib.util.find_spec('matplotlib').origin).parent/'mpl-data'/'fonts'/'ttf'
    letters='0123456789'+title
    bank=[]
    for size in (22,25,27,29,33,36):
      font=ImageFont.truetype(str(folder/'DejaVuSans.ttf'),size)
      for ch in letters:
        mask=font.getmask(ch,mode='L')
        bank.append(glyph(np.array(mask,dtype=np.uint8).reshape(mask.size[::-1])>130))
    return np.stack([v for v,r in bank]),np.array([r for v,r in bank]),len(letters)

  def score(a,slices):
    rows=[glyph(a[:,u:v]) for u,v in slices]
    pixels=np.stack([v for v,r in rows])
    ratios=np.array([r for v,r in rows])
    fit=2*(pixels@bank.T)/(pixels.sum(1)[:,None]+bank.sum(1)[None,:])
    fit-=.15*np.abs(np.log(ratios[:,None]/aspect[None,:]))
    return fit.reshape(len(rows),-1,chars).max(1)

  def cell(area):
    lines=spans(area.any(1))
    if len(lines) not in (1,2,3): return None
    y0,y1=lines[0]
    if not 10<=y1-y0<=65: return None
    a=area[y0:y1]
    runs=spans(a.any(0))
    if len(runs)==len(title) and len(lines)==1:
      fits=score(a,runs)[np.arange(len(title)),10+np.arange(len(title))]
      if fits.mean()>.72 and fits.min()>.42:
        return dict(header=round(float(fits.mean()),3))
    if len(runs) not in (11,12): return None
    digits=[]
    for i,(x0,x1) in enumerate(runs):
      h=np.count_nonzero(a[:,x0:x1].any(1))
      short=i in (len(runs)-6,len(runs)-3)
      if short and not (h<.28*len(a) and x1-x0>=h): return None
      if not short:
        if h<.8*len(a): return None
        digits.append((x0,x1))
    fit=score(a,digits)[:,:10]
    chosen=fit.argmax(1)
    best=fit.max(1)
    margin=best-np.sort(fit,axis=1)[:,-2]
    text=''.join(map(str,chosen))
    if best.min()<.66 or best.mean()<.77 or margin.min()<.025: return None
    try:
      day=date(int(text[-8:-4]),int(text[-4:-2]),int(text[-2:]))
    except ValueError:
      return None
    return dict(number=int(text[:-8]),date=day.isoformat(),min_fit=round(float(best.min()),3),
                min_margin=round(float(margin.min()),3),mean_fit=round(float(best.mean()),3))

  try:
    ink=load(path)
    title='ISSUE/REVISION'
    bank,aspect,chars=templates()
    h,w=ink.shape
    columns=spans(ink.sum(0)>.65*h)
    if not 2<=len(columns)<=24: return None
    found=[]
    for x0,x1 in zip(columns[:-1,1],columns[1:,0]):
      if not .045*w<x1-x0<.28*w: continue
      table=ink[:,x0:x1]
      bars=spans(table.sum(1)>.965*(x1-x0))
      if not 4<=len(bars)<=100: continue
      rows=[]
      for t,b in zip(bars[:-1,1],bars[1:,0]):
        item=cell(table[t:b])
        if not item:
          rows=[]
        elif 'header' in item:
          if rows and all(i['number']>j['number'] and i['date']>=j['date'] for i,j in zip(rows,rows[1:])):
            found.append(dict(header_fit=item['header'],box=[int(x0),rows[0]['y'],int(x1),int(b)],rows=rows))
          rows=[]
        else:
          rows.append(dict(y=int(t),**item))
    return found[0] if len(found)==1 else None
  except (OSError,ValueError,ImportError,TypeError,AttributeError,SyntaxError,Image.DecompressionBombError):
    return None
