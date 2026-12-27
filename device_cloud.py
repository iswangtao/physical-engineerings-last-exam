def cloud(path):
  """Locate a single top and two side scalloped edges. XYXY, end-exclusive."""
  import io,os,stat
  import numpy as np
  from PIL import Image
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

  def triangle(a,box,p):
    # Require a horizontal base and both flanks before reading a single digit.
    import importlib.util
    from pathlib import Path
    from PIL import ImageFont
    font=importlib.util.find_spec("matplotlib")
    if not font: return None
    folder=Path(font.origin).parent/"mpl-data"/"fonts"/"ttf"
    digits=[]
    for corner in (box[0],box[2]):
      left=max(0,round(corner-3*p))
      for base in range(box[1],min(len(a),round(box[1]+2*p))):
        row=a[base,left:round(corner+3*p)]
        runs=np.flatnonzero(np.diff(np.r_[False,row,False])).reshape(-1,2)+left
        for x,x1 in runs:
          width=x1-x
          if not 2*p<=width<=4*p or base<width: continue
          cx=int((x+x1)/2)
          if abs(cx-corner)>p: continue
          t=np.linspace(.05,.94,40)
          y=base-np.rint(.866*width*t).astype(int)
          dx=np.rint(.5*(width-3)*(1-t)).astype(int)
          if min(a[y,cx-dx].mean(),a[y,cx+dx].mean())<.70: continue
          w=round(width*.14)
          glyph=a[base-round(.47*width):base-round(.10*width),cx-w:cx+w]
          if not glyph.any() or glyph[:,[0,-1]].any() or glyph[[0,-1]].any(): continue
          glyph=glyph[glyph.any(1)][:,glyph.any(0)]
          h,w=glyph.shape
          if not .16*width<h<.36*width or not .28*h<w<1.05*h: continue
          scores=np.zeros(10)
          for face in ('DejaVuSans.ttf','DejaVuSans-Bold.ttf'):
            for size in range(round(1.3*h),round(1.55*h)+1):
              f=ImageFont.truetype(str(folder/face),size)
              for k in range(10):
                mask=f.getmask(str(k),mode='L')
                g=np.array(mask,dtype=np.uint8).reshape(mask.size[::-1])>124
                g=g[g.any(1)][:,g.any(0)]
                if max(abs(h-g.shape[0]),abs(w-g.shape[1]))>2: continue
                r=g[np.ix_(((np.arange(h)+.5)*len(g)/h).astype(int),
                           ((np.arange(w)+.5)*g.shape[1]/w).astype(int))]
                scores[k]=max(scores[k],2*(r&glyph).sum()/(r.sum()+glyph.sum()))
          best=int(scores.argmax())
          margin=scores[best]-sorted(scores)[-2]
          if scores[best]>.83 and margin>.08:
            digits.append((float(scores[best]),best,float(margin),cx,base))
            break
        if digits: break
    if digits:
      score,k,margin,x,y=max(digits)
      return dict(number=k,dice=round(score,3),margin=round(margin,3),base_midpoint=[x,y])

  def ridges(a,signs):
    # At the crest of a semicircle dark intervals recur at the arc pitch.
    # One radius inward the same centre is white, flanked by two dark shoulders.
    H,W=a.shape
    edges=[]
    for v in range(3,H-3):
      row=a[v]
      ends=np.flatnonzero(row[:-1]!=row[1:])+1
      if row[0]: ends=ends[1:]
      if len(ends)<14: continue
      if len(ends)>3000: return []
      b,e=ends[:len(ends)//2*2].reshape(-1,2).T
      c=(b+e-1)*.5
      w=e-b
      pitch=np.diff(c)
      ok=((pitch>=12)&(pitch<=96)&(w[:-1]>.22*pitch)&(w[:-1]<.69*pitch)&
          (abs(w[1:]-w[:-1])<=2))
      ix=np.flatnonzero(ok[:-1]&ok[1:]&(abs(np.diff(pitch))<=1.6))+1
      if len(ix)<5: continue
      for sign in signs:
        p=(c[ix+1]-c[ix-1])/2
        x=c[ix]
        top=np.rint(x).astype(int)
        y=v+sign*np.rint(p*.32).astype(int)
        if min(y)<0 or max(y)>=H: continue
        L=np.rint(x-.46*p).astype(int)
        R=np.rint(x+.46*p).astype(int)
        good=(~a[v-sign*3,top]&~a[y,top]&a[y,L]&a[y,R])
        if good.sum()<5: continue
        vals=x[good]
        period=float(np.median(p[good]))
        for g in np.split(vals,np.flatnonzero(np.diff(vals)>period*6.3)+1):
          if len(g)<5: continue
          gaps=np.diff(g)
          steps=np.maximum(1,np.rint(gaps/period))
          pitch2=float(gaps.sum()/steps.sum())
          if abs(gaps-steps*pitch2).max()>2 or len(g)<.45*(1+steps.sum()): continue
          edges.append((v,sign,pitch2,float(g[0]-pitch2),float(g[-1]+pitch2),len(g)))
          if len(edges)>80: return []
    return edges

  try:
    ink=load(path)
    tops=ridges(ink,(1,))
    if not tops: return None
    sides=ridges(ink.T,(-1,1))
    found=[]
    for y,_,p,x0,x1,nt in tops:
      candidates=[e for e in sides if abs(e[2]-p)<.045*p and abs(e[3]-y-p)<2.6*p]
      for l,sl,pl,tl,bl,nl in candidates:
        if sl!=1 or abs(x0-l-p)>2.6*p: continue
        for r,sr,pr,tr,br,nr in candidates:
          if sr!=-1 or abs(r-x1-p)>2.6*p or abs(bl-br)>1.6*p: continue
          if min(r-l,bl-y,br-y)<7*p: continue
          if len(found)>64: return None
          bottom=round((bl+br+pl+pr)/2)
          found.append((nt+nl+nr,[l,y,r+1,min(bottom,len(ink))],[p,pl,pr],[nt,nl,nr]))
    if not found: return None
    _,box,periods,counts=max(found)
    if any(max(abs(a-b) for a,b in zip(box,other[1]))>.4*periods[0] for other in found): return None
    try:
      tag=triangle(ink,box,periods[0])
    except (OSError,ValueError,ImportError,TypeError):
      tag=None
    return dict(box=box,tag=tag,pitches=[round(f,3) for f in periods],tested_crests=counts,
                edges=['top','left','right'],bottom='estimated from sides; no closure required')
  except (OSError,ValueError,SyntaxError,Image.DecompressionBombError):
    return None
