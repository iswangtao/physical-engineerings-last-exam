def read_notes(path):
  """Read a boxed keynote list in upright uppercase sans-serif lettering.

  Pixel boxes are half-open. Each score is the lowest shape similarity in
  the entry. Margin is the smallest lead over another character, not a
  probability. Return no reading on an ambiguous or incomplete table.
  """
  import importlib.util, io, os, re, stat
  from pathlib import Path
  import numpy as np
  from PIL import Image, ImageDraw, ImageFont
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
    with Image.open(io.BytesIO(raw),formats=('PNG','JPEG')) as im:
      if (min(im.size)<400 or im.width*im.height>36000000 or max(im.size)>36000 or
          im.mode not in ('RGB','RGBA','L') or getattr(im,'is_animated',False) or
          im.getexif().get(274,1)!=1):
        raise ValueError()
      layer=im.convert('L')
      if im.mode=='RGBA':
        layer.paste(255,mask=im.getchannel('A').point(lambda a:255 if a<201 else 0))
      return np.asarray(layer)

  def panels(im):
    # Repeated horizontal rules sharing both ends. Never assume a corner.
    h,w=im.shape
    step=max(2,w//1024)
    dark=im[:,::step]<128
    diff=np.diff(np.pad(dark.view('i1'),((0,0),(1,1))))
    if np.count_nonzero(diff)>400000:
      return
    left=np.flatnonzero(diff>0)
    right=np.flatnonzero(diff<0)
    take=np.flatnonzero(right-left>=max(12,dark.shape[1]/16))
    if len(take)>6000:
      return
    groups={}
    for a,b in zip(left[take].tolist(),right[take].tolist()):
      y,i=divmod(a,diff.shape[1])
      j=b%diff.shape[1]
      lines=groups.setdefault((i,j),[])
      if lines and lines[-1][1]==y:
        lines[-1][1]+=1
      else:
        lines.append([y,y+1])
    for (i,j),rules in groups.items():
      l,r=i*step,(j-1)*step
      for (_,t),(u,d),(b,_) in zip(rules,rules[1:],rules[2:]):
        if (24<=u-t<=135 and r-l>=5*(u-t) and
            1.1*(u-t)<b-d<min(1600,40*(u-t)) and (r-l)*(b-t)<2500000):
          pad=max(step+1,(u-t)//7)
          yield l+pad,r-pad,t,u,d,b

  def glyph(a):
    a=np.asarray(Image.fromarray(a).resize((19,19),Image.Resampling.BILINEAR),float)/255
    # Counters distinguish O from C. Centre-right strokes distinguish G from C.
    ids,_=ndimage.label(ndimage.binary_fill_holes(a>.42)&(a<=.42))
    holes=np.count_nonzero(np.bincount(ids.ravel())[1:]>=8)
    a=ndimage.gaussian_filter(a,.7)
    z=np.concatenate([a.ravel(),[holes*5,a[8:12,11:16].mean()*5]])
    return z/np.linalg.norm(z)

  letters='ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<>.-'
  def bank(bold):
    folder=Path(importlib.util.find_spec('matplotlib').origin).parent/'mpl-data'/'fonts'/'ttf'
    face='DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
    f=ImageFont.truetype(str(folder/face),48)
    vectors=[]
    sizes=[]
    for ch in letters:
      image=Image.new('L',(96,96),0)
      ImageDraw.Draw(image).text((0,0),ch,font=f,fill=255)
      l,t,r,b=image.getbbox()
      vectors.append(glyph(np.asarray(image)[t:b,l:r]))
      sizes.append(((r-l)/(b-t),b-t))
    size=np.array(sizes)
    size[:,1]/=size[0,1]
    return np.stack(vectors),size

  def rows(im,l,r,t,b):
    patch=255-im[t:b,l:r]
    mask=patch.max(1)>125
    bounds=np.flatnonzero(np.diff(np.r_[False,mask,False])).reshape(-1,2)
    if not 0<len(bounds)<=32:
      return []
    out=[]
    for y,z in bounds.tolist():
      if not 10<=z-y<=58:
        return []
      out.append((patch[y:z],l,t+y))
    return out

  def decode(band,refs,heading=False):
    c,l,top=band
    ids,n=ndimage.label(c>105,np.ones((3,3)))
    if n==0 or n>180 or (heading and n!=len('SHEETKEYNOTES')):
      return
    vecs,sizes=refs
    chars=[]
    for k,(ys,xs) in enumerate(ndimage.find_objects(ids),1):
      w=xs.stop-xs.start
      h=ys.stop-ys.start
      if w*h<3 or w>len(c)*1.6:
        return
      labels=ids[ys,xs]
      raw=c[ys,xs]*((labels==k)|(labels==0))
      score=(vecs@glyph(raw)-.09*np.abs(np.log(sizes[:,0]*h/w))
             -.22*np.abs(np.log(sizes[:,1]*len(c)/h)))
      j,i=score.argsort()[-2:]
      if score[i]<.79 or score[i]-score[j]<.003:
        return
      chars.append((xs.start,xs.stop,letters[i],float(score[i]),float(score[i]-score[j])))
    chars.sort()
    text=''.join((' ' if k and a-chars[k-1][1]>.35*len(c) else '')+ch
                 for k,(a,b,ch,_,__) in enumerate(chars))
    return dict(text=text,box=[l+chars[0][0],top,l+chars[-1][1],top+len(c)],
                score=round(min(q[3] for q in chars),4),margin=round(min(q[4] for q in chars),4))

  def read():
    im=load(path)
    frames=list(panels(im))
    if not 1<=len(frames)<=80:
      return {}
    title=bank(True)
    found=[]
    for l,r,t,u,d,b in frames:
      hdr=rows(im,l,r,t,u)
      if len(hdr)!=1:
        continue
      head=decode(hdr[0],title,True)
      if head and head['text']=='SHEET KEYNOTES':
        found.append((head,rows(im,l,r,d,b)))
    if len(found)!=1:
      return {}
    head,lines=found[0]
    if not lines:
      return {}
    regular=bank(False)
    items=[]
    seen=set()
    for band in lines:
      row=decode(band,regular)
      if not row:
        return {}
      entry=re.fullmatch(r'([1-9]\d{0,2})\. <\1> ([A-Z].+)',row['text'])
      if entry:
        num=int(entry[1])
        if num in seen or len(items)>=16:
          return {}
        seen.add(num)
        row.update(id=num,text=entry[2])
        items.append(row)
      elif items and re.fullmatch(r'[A-Z][A-Z0-9 .-]*',row['text']):
        item=items[-1]
        if row['box'][0]<=item['box'][0]:
          return {}
        item['text']+=' '+row['text']
        item['box'][2:]=[max(row['box'][2],item['box'][2]),row['box'][3]]
        for k in ('score','margin'):
          item[k]=min(item[k],row[k])
      else:
        return {}
    if any(not it['text'].endswith('.') or len(it['text'])>512 for it in items):
      return {}
    return dict(heading=head['box'],items=items)

  try:
    return read()
  except (ValueError,OSError,ImportError,Image.DecompressionBombError):
    return {}
