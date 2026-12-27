def classify(partition):
  """Link printed partition declarations to nearby tagged wall bands and dot fields."""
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
    with Image.open(io.BytesIO(raw),formats=('PNG','JPEG')) as im:
      if (min(im.size)<400 or im.width*im.height>36000000 or max(im.size)>36000 or
          im.mode not in ('RGB','RGBA','L') or getattr(im,'is_animated',False) or
          im.getexif().get(274,1)!=1):
        raise ValueError()
      layer=im.convert('L')
      if im.mode=='RGBA':
        layer.paste(255,mask=im.getchannel('A').point(lambda a:255 if a<201 else 0))
      return np.asarray(layer)<138

  def raster(a):
    h,w=a.shape
    glyph=a[np.ix_(((np.arange(24)+.5)/24*h).astype(int),
                   ((np.arange(20)+.5)/20*w).astype(int))]
    return glyph.astype('f').ravel(),w/h

  def components(ink):
    # Stripe overlap prevents cutting glyphs on a strip boundary.
    for top in range(0,len(ink),320):
      start=max(0,top-1)
      labels,n=ndimage.label(ink[start:top+368],np.ones((3,3)))
      if n>30000:
        raise ValueError()
      for index,(y,x) in enumerate(ndimage.find_objects(labels),1):
        t=start+y.start
        h=y.stop-y.start
        if top<=t<top+320 and 11<=h<=45 and 2<=x.stop-x.start<55:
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
    data=[d for d in data if abs(d[3]-pitch)<=pitch*.14]
    alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    folder=Path(importlib.util.find_spec("matplotlib").origin).parent/"mpl-data"/"fonts"/"ttf"
    refs=[]
    for size in (21,25,28,34):
      font=ImageFont.truetype(str(folder/"DejaVuSans.ttf"),size)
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
      if scores[i]>=.60:
        tokens.append((y+h/2,x,end,alphabet[i%len(alphabet)],float(scores[i])))
    rows=[]
    for char in sorted(tokens):
      if not rows or char[0]-rows[-1][0][0]>pitch*.15:
        rows.append([])
      rows[-1].append(char)
    lines=[]
    for row in rows:
      prev=None
      for y,x,right,c,q in sorted(row,key=lambda d:d[1]):
        if prev is None or x-prev>pitch*2.75:
          lines.append([])
        if not lines[-1] or x-prev>pitch*.34:
          lines[-1].append([])
        lines[-1][-1].append((x,right,round(y),c,q))
        prev=right
    return pitch,lines

  def wall(x,y,h):
    # Look for a pair of long rulings alongside the tag in either orientation.
    # The two exposed ends must independently show the same texture.
    def pattern(b):
      density=b.mean()
      if density<.055:
        return 'plain'
      k=max(2,round(.22*h))
      if not .11<density<.58 or b.shape[1]<=2*k:
        return
      def diagonal(a):
        left=a[:-k,:-k]
        return (left & a[k:,k:]).sum()/max(1,left.sum())
      lo,hi=sorted((diagonal(b),diagonal(b[:,::-1])))
      if lo>.41:
        return 'cross'
      if hi>.72 and lo<.29:
        return 'diagonal'
    hits=[]
    d=round(4.3*h)
    for a,u,v in ((ink,x,y),(ink.T,y,x)):
      if u<d or v<9*h:
        continue
      z=a[v-9*h:v+9*h,u-d:u+d]
      if z.shape!=(18*h,2*d):
        continue
      axis=z.mean(0)>.68
      bars=np.flatnonzero(np.diff(np.r_[False,axis,False])).reshape(-1,2)
      for (a0,b0),(a1,b1) in zip(bars,bars[1:]):
        if (not .32*h<=a1-b0<=2*h or max(b0-a0,b1-a1)>.36*h or
            not .65*h<=abs((a1+b0)/2-d)<=3.25*h or a0<=d<=b1):
          continue
        p=pattern(z[:7*h,b0:a1])
        if p and p==pattern(z[-7*h:,b0:a1]):
          hits.append(p)
    if len(hits)==1:
      return hits[0]

  def dots(x,y,h):
    # Count aligned rows of small solid marks on both sides of a field label.
    def grid(roi):
      arr,n=ndimage.label(roi)
      rows=[]
      for i,(a,b) in enumerate(ndimage.find_objects(arr),1):
        dy,dx=a.stop-a.start,b.stop-b.start
        if (.14*h<=min(dx,dy) and max(dx,dy)<=.38*h and
            max(dx,dy)<=1.4*min(dx,dy) and (arr[a,b]==i).mean()>.55):
          rows.append(((a.start+a.stop)/2,(b.start+b.stop)/2))
      bands=[]
      for v,u in sorted(rows):
        if not bands or v-bands[-1][0]>.1*h:
          bands.append([v,[]])
        bands[-1][1].append(u)
      good=[]
      for v,centres in bands:
        steps=np.diff(sorted(centres))
        near=steps[(steps>.3*h)&(steps<h)]
        if len(near)>=3 and near.max()<=1.25*near.min():
          good.append(v)
      sep=np.diff(good)
      return ((sep>.3*h)&(sep<h)).sum()>=2
    return (x>=3*h and y>=7*h and grid(ink[y-7*h:y-h,x-3*h:x+3*h])
            and grid(ink[y+h:y+7*h,x-3*h:x+3*h]))

  try:
    ink=load(partition)
    h,lines=lettering(ink)
    materials={}
    tagged=defaultdict(list)
    notes={}
    damp_note=False
    wet=[]
    for line in lines:
      words=[''.join(letter[3] for letter in word) for word in line]
      text=' '.join(words)
      scores=[letter[4] for word in line for letter in word]
      if min(scores)<.62 or np.mean(scores)<.74:
        continue
      if re.search(r'\b(NOT|NO|DELETE|VOID|EXCEPT|UNRATED|NON|REPLACE)\b',text):
        continue
      if ('DAMP' in words and 'LOCATION' in text and
          (any(w.startswith('HAT') for w in words) or words.count('DAMP')>1)):
        damp_note=True
        if words[0].isdigit():
          notes['dots']=words[0]
      for i,token in enumerate(words):
        word=line[i]
        x=(word[0][0]+word[-1][1])//2
        y=word[0][2]
        if token=='DAMP' and len(words)<=3 and dots(x,y,h):
          wet.append([x,y])
        if not re.fullmatch('[A-Z][0-9]{1,2}',token) or min(c[4] for c in word)<.7:
          continue
        if len(words)==1:
          kind=wall(x,y,h)
          if kind:
            tagged[token].append((kind,x,y))
        elif any(w in words[:i] for w in ('TYPE','PARTITION','WALL')):
          desc=''.join(words[i+1:])
          if re.search(r'FIRE|RATED|HOUR|[0-9]HR',desc):
            if not (re.search(r'(?:TWO|(?<![0-9])2)(?:HOUR|HR)',desc)
                    and re.search(r'FIRE|RATED',desc)):
              return {}
            material='RATED-2HR'
          elif 'MASONRY' in desc and 'STUD' not in desc:
            material='DRY-MASONRY'
          elif 'STUD' in desc and 'MASONRY' not in desc:
            material='DRY-STUD'
          else:
            continue
          if materials.setdefault(token,material)!=material:
            return {}
          if words[0].isdigit():
            notes[token]=words[0]
    if (not damp_note or not wet or len(materials)!=3 or set(materials)!=set(tagged)
        or len(set(materials.values()))!=3):
      return {}
    order=['plain','diagonal','cross']
    mapping={}
    for token,hits in tagged.items():
      for kind,x,y in hits:
        if mapping.setdefault(kind,token)!=token:
          return {}
    if set(mapping)!=set(order):
      return {}
    key=' '.join(k+'='+materials[mapping[k]] for k in order)+' dots=DAMP'
    ref='Partition notes'
    if len(notes)==len(mapping)+1:
      ref+=' '+', '.join(sorted(set(notes.values()),key=int))
    evidence=ref+' and adjacent wall tags indicate '+', '.join(
        f'{kind} {tag} ({materials[tag]})' for kind,tag in sorted(mapping.items()))
    return dict(key=key,evidence=evidence+'. A DAMP label lies between rows of dots.',
                tags=dict(tagged),dots=wet,notes=notes)
  except (OSError,ImportError,ValueError,ArithmeticError,TypeError,IndexError,AttributeError):
    return {}
