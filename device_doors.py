def doors(path):
  """Read a ruled door schedule. Pixel coordinates are label centres."""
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
      if 3<=len(rules)<=96:
        yield i*step,(j-1)*step,rules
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

  def decode(band,refs):
    c,l,top=band
    ids,n=ndimage.label(c>105,np.ones((3,3)))
    if n==0 or n>180:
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

  def runs(m):
    return np.flatnonzero(np.diff(np.r_[False,m,False])).reshape(-1,2).tolist()

  def cell(a,b,t,d,refs):
    pad=max(3,(b-a)//6)
    rr=rows(im,a+pad,b-pad,t,d)
    return decode(rr[0],refs) if len(rr)==1 else None

  def table():
    found=[]
    attempts=0
    for l,r,ls in panels(im):
      pad=max(3,im.shape[1]//512)
      left=max(0,l-pad)
      for k,(_,t) in enumerate(ls[:-2]):
        y,b=ls[k+1]
        if not 25<=y-t<=120:
          continue
        def columns(u,v):
          bands=runs((im[u:v,left:r+pad]<128).mean(0)>.9)
          return [left+(a+b)//2 for a,b in bands]
        xs=columns(t,y)
        if not 3<=len(xs)<=16 or abs(xs[0]-l)>pad or abs(xs[-1]-r)>pad:
          continue
        attempts+=1
        if attempts>24:
          raise ValueError()
        tags={}
        for x,z in zip(xs,xs[1:]):
          if z-x<(y-t)*2:
            continue
          h=cell(x,z,t,y,bold)
          if h and h['text'] in ('MARK','EGRESS'):
            if h['text'] in tags:raise ValueError()
            tags[h['text']]=(x,z)
        if len(tags)!=2:
          continue
        items={}
        for (_,u),(v,_) in zip(ls[k+1:],ls[k+2:]):
          if not .45*(y-t)<=v-u<=1.3*(y-t) or columns(u,v)!=xs:
            if .45*(y-t)<=v-u<=1.3*(y-t):raise ValueError()
            break
          m=cell(*tags['MARK'],u,v,regular)
          e=cell(*tags['EGRESS'],u,v,regular)
          if not m or not e or not re.fullmatch('D-[0-9]{1,4}',m['text']) or e['text'] not in ('YES','NO'):
            raise ValueError()
          key=m['text']
          if key in items or len(items)>=32:raise ValueError()
          items[key]=dict(egress=e['text']=='YES',mark_box=m['box'],egress_box=e['box'],
                          score=min(m['score'],e['score']),centre=None,wall=None,pattern=None)
          end=v
        if items:
          found.append((items,[l,t,r,end]))
    if len(found)!=1:raise ValueError()
    return found[0]

  def detect(items,area):
    l,t,r,b=area
    sample=next(iter(items.values()))['mark_box']
    h=sample[3]-sample[1]
    width=max(row['mark_box'][2]-row['mark_box'][0] for row in items.values())
    nread=0
    for top in range(0,len(im),320):
      start=max(0,top-1)
      ids,n=ndimage.label(im[start:top+320+2*h]<150,np.ones((3,3)))
      if n>32000:raise ValueError()
      for ys,xs in ndimage.find_objects(ids):
        x,y,z=xs.start,start+ys.start,start+ys.stop
        if (not top<=y<top+320 or l<=x<=r and t<=y<=b or
            not .9*h<=z-y<=1.1*h or not .7*h<=xs.stop-x<=1*h or x<h):
          continue
        if (im[y:z,x-h//4:x]<150).any():
          continue
        patch=im[y:z,x:x+width+2]
        if patch.shape[1]<width or np.count_nonzero(patch<150)<.16*h*width:
          continue
        nread+=1
        if nread>2500:raise ValueError()
        ans=decode((255-patch,x,y),regular)
        if ans and ans['text'] in items:
          yield ans

  def wall(u,v,h):
    def pattern(q):
      if q.mean()<.07:return 'plain'
      k=max(2,round(.2*h))
      if not .11<q.mean()<.58 or q.shape[1]<=2*k:return
      # Dot overlay may bleed across the edge of a double line.
      if q.mean()<.3:
        ys=[(a+b)/2 for a,b in runs(q.any(1)) if .12*h<=b-a<=.43*h]
        steps=np.diff(ys)
        if len(steps)>=3 and steps.min()>.3*h and steps.max()<.9*h and steps.max()<1.25*steps.min():
          return 'dotted'
      def diag(a):
        left=a[:-k,:-k]
        return (left&a[k:,k:]).sum()/max(1,left.sum())
      lo,hi=sorted((diag(q),diag(q[:,::-1])))
      if lo>.41:return 'cross'
      if hi>.72 and lo<.29:return 'diagonal'
    hits={}
    for layer,x,y,turn in ((im,u,v,False),(im.T,v,u,True)):
      if x<2*h or x+2*h>layer.shape[1]:continue
      ends=[]
      for sign in (-1,1):
        support={}
        for g in range(1,8):
          a,b=sorted([y+sign*g*h,y+sign*(g+3)*h])
          if a<0 or b>len(layer):continue
          band=layer[a:b,x-2*h:x+2*h]<138
          bars=runs(band.mean(0)>.82)
          for (a0,b0),(a1,b1) in zip(bars,bars[1:]):
            if not (.32*h<=a1-b0<=2*h and max(b0-a0,b1-a1)<.36*h):continue
            c=round(x-2*h+(a1+b0)/2)
            p=pattern(band[:,b0:a1])
            if p and abs(c-x)<=1.25*h:
              support.setdefault((c,p),(g,a1-b0))
        ends.append(support)
      for (c,p),(g,w) in ends[0].items():
        for (z,q),(j,ww) in ends[1].items():
          if p!=q or abs(z-c)>.16*h or abs(w-ww)>.23*h or min(g,j)>1:continue
          hits[(turn,p,c,z)]=(g+j,max(g,j))
    if hits and len({(t,p) for t,p,c,z in hits})==1:
      axes=[(c+z)/2 for t,p,c,z in hits]
      if max(axes)-min(axes)<=.21*h:
        turn,p,c,z=min(hits,key=hits.get)
        mid=round((c+z)/2,1)
        return ([u,mid] if turn else [mid,v]),p,hits[(turn,p,c,z)][1]
    return None,None,None
  try:
    im=load(path)
    bold=bank(True)
    regular=bank(False)
    items,area=table()
    hits={key:[] for key in items}
    for a in detect(items,area):
      hits[a['text']].append(a)
    for key,row in items.items():
      row['matches']=len(hits[key])
      if len(hits[key])!=1:continue
      tag=hits[key][0]
      l,t,r,b=tag['box']
      x,y=(l+r)//2,(t+b)//2
      point,texture,support=wall(x,y,b-t)
      row.update(centre=[x,y],plan_box=tag['box'],plan_score=tag['score'],
                 wall=point,pattern=texture if texture!='dotted' else None,
                 support=support,dotted=texture=='dotted')
    return items
  except (ValueError,OSError,ImportError,Image.DecompressionBombError):
    return {}
