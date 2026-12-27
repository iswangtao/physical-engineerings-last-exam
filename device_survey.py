def scan(legend, plans, accept_labels=None):
  """Survey framed sheets at the legend's plot scale.

  Half-open bounds, native pixels, one-based inferred legend rows. Each hit is
  [row,x,y,foreground Dice]. Fragmented marks use a different test and need
  visual confirmation. Unclassified components for review are [x,y,w,h].
  No orientation correction, note interpretation or cross-sheet accounting.
  """
  import io, os, stat
  from collections import defaultdict
  import numpy as np
  from PIL import Image, ImageChops
  from scipy import ndimage, fft

  def require(ok, message):
    if not ok:
      raise ValueError(message)

  def load(path):
    require(isinstance(path,str) and len(path)<=1024 and '\\' not in path
            and all(p not in ('','.','..') and p.isprintable() for p in path.split('/')),
            'expected a project relative path')
    fd=os.open('.', os.O_DIRECTORY|os.O_RDONLY)
    try:
      parts=path.split('/')
      for i,part in enumerate(parts):
        flags=os.O_NONBLOCK if i+1==len(parts) else os.O_DIRECTORY
        child=os.open(part, flags|os.O_RDONLY|os.O_NOFOLLOW, dir_fd=fd)
        os.close(fd)
        fd=child
      st=os.fstat(fd)
      require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 0<st.st_size<=12<<20,
              'expected individual image up to 12 MiB')
      with os.fdopen(fd,'rb',closefd=False) as f:
        raw=f.read((12<<20)+1)
      require(len(raw)==st.st_size,'changed image')
    finally:
      os.close(fd)
    with Image.open(io.BytesIO(raw),formats=('PNG','JPEG')) as im:
      require(400<=min(im.size) and im.width*im.height<=36000000 and max(im.size)<=36000 and
              im.mode in ('RGB','RGBA','L') and not getattr(im,'is_animated',False) and
              im.getexif().get(274,1)==1,'expected upright single drawing')
      if im.mode=='L':
        return np.asarray(im)
      layer=ImageChops.lighter(im.getchannel('R'),im.getchannel('G'))
      layer=ImageChops.lighter(layer,im.getchannel('B'))
      if im.mode=='RGBA':
        layer.paste(255,mask=im.getchannel('A').point(lambda v: 255 if v<=200 else 0))
      return np.asarray(layer)

  def components(mask):
    labels,n=ndimage.label(mask,np.ones((3,3)))
    require(n<=100000,'dense linework')
    return ndimage.find_objects(labels)

  def templates(mask):
    centers=defaultdict(set)
    minimum=max(8, round(min(mask.shape)*.0045))
    for ys,xs in components(mask):
      w,h=xs.stop-xs.start,ys.stop-ys.start
      if minimum<=min(w,h) and max(w,h)<=10*minimum:
        centers[(xs.start+xs.stop)//2].add((ys.start+ys.stop)//2)
    found=[]
    for x,items in centers.items():
      if not 5<=len(items)<=24:
        continue
      ys=np.array(sorted(items))
      pitch=float(np.median(np.diff(ys)))
      if not 16<=pitch<=min(mask.shape)/5:
        continue
      k=np.rint((ys-ys[0])/pitch).astype(int)
      fit=np.abs(ys-ys[0]-k*pitch)<=pitch*.12
      if fit.sum()<5 or k[-1]>=24 or fit.sum()<.65*(k[-1]+1) or len(set(k))!=len(k):
        continue
      slope,base=np.polyfit(k[fit],ys[fit],1)
      margin=round(slope*.38)
      if not 10<=margin<=96:
        continue
      rows=[]
      for i in range(int(k[-1])+1):
        y=round(base+i*slope)
        if x-margin<0 or y-margin<0 or y+margin>=mask.shape[0] or x+margin>=mask.shape[1]:
          break
        patch=mask[y-margin:y+margin+1,x-margin:x+margin+1]
        if not patch.any() or patch[[0,-1]].any() or patch[:,[0,-1]].any():
          break
        iy,ix=np.nonzero(patch)
        a,b=int(ix.min()),int(iy.min())
        mark=patch[b:iy.max()+1,a:ix.max()+1].copy()
        if min(mark.shape)<5 or max(mark.shape)>64 or not (a<=margin<=ix.max() and b<=margin<=iy.max()):
          break
        rows.append((i+1,x,y,margin-a,margin-b,mark))
      if len(rows)==k[-1]+1:
        found.append(rows)
      require(len(found)<=1,'ambiguous legend')
    require(found,'no regular symbol column')
    return found[0]

  def runs(mask):
    return np.flatnonzero(np.diff(np.r_[False,mask,False])).reshape(-1,2).tolist()

  def regions(dark):
    h,w=dark.shape
    g=max(2,round(min(h,w)*.003))
    xs,ys=runs(dark.sum(0)>.83*h),runs(dark.sum(1)>.83*w)
    require(len(xs)==3 and len(ys)==2,'no unique frame')
    left,divider,right=xs
    top,bottom=ys
    x,y=left[1]+g,top[1]+g
    stop,end=divider[0]-g,bottom[0]-g
    side=dark[y:end,divider[1]:right[0]]
    require(stop-x>.55*w and end-y>.6*h and .04*w<side.shape[1]<.25*w
            and dark[y:end,divider[0]:divider[1]].any(1).mean()>.98
            and len(runs(side.mean(1)>.75))>=2,'ambiguous side block')
    pane=dark[y:end,x:stop]
    height,width=pane.shape
    lines=[]
    for a,b in runs(pane.sum(1)>.50*width):
      if a<.30*height:
        continue
      row=a+int(pane[a:b].sum(1).argmax())
      bars=[(i,j) for i,j in runs(pane[row]) if j-i>=.10*width]
      if bars and bars[0][0]<.05*width and sum(j-i for i,j in bars)>(.5 if len(bars)>1 else .55)*width:
        lines.append((row,bars))
    require(lines,'missing view rule')
    if len(lines)==1 and len(lines[0][1])==1:
      row,bars=lines[0]
      col=bars[0][1]
      body=pane[:row-g,:col]
      xs=np.flatnonzero(body.mean(0)>.40)
      require(len(xs)>1 and xs[-1]-xs[0]>.25*col,'missing vertical edges')
      l,r=int(xs[0]),int(xs[-1])+1
      ys=np.flatnonzero(body[:,l:r].mean(1)>.40)
      require(len(ys)>1 and ys[-1]-ys[0]>.45*row,'missing horizontal edges')
      t,b=int(ys[0]),int(ys[-1])+1
      view=body[t:b,l:r]
      edges=(view[:,0],view[0],view[:,-1],view[-1])
      require(all(sum(p.mean()>.15 for p in np.array_split(edge,10))>=8 for edge in edges)
              and view.mean()<.12 and max(len(runs(view.mean(i)>.85)) for i in (0,1))<8,
              'ambiguous view perimeter')
      return [[x+l,y+t,x+r,y+b]]
    require(1<=len(lines)<=4 and all(2<=len(bars)<=6 for _,bars in lines),'mixed view rules')
    views=[]
    prev=0
    for row,bars in lines:
      span=row-prev
      require(span>.22*height,'overlapping titles')
      t=prev+(round(.08*span) if prev else 0)
      b=row-round(.085*span)
      for l,r in bars:
        view=pane[t:b,l:r]
        require(view.mean()<.15 and (view.mean(0)>.45).any(),'uncertain detail frame')
        views.append([x+l,y+t,x+r,y+b])
      prev=row
    return views

  require(isinstance(plans,dict) and 1<=len(plans)<=16 and
          all(isinstance(i,str) for i in plans),'expected a sheet mapping')
  ref=load(legend)<100
  rows=templates(ref)
  shape=ref.shape
  marks=[[row,x,y,*mark.shape[::-1]] for row,x,y,_,_,mark in rows]
  if accept_labels is not None:
    accept_labels(ref,marks)
  del ref
  side=max(max(mark.shape) for *_,mark in rows)
  min_side=min(min(mark.shape) for *_,mark in rows)
  min_ink=min(int(mark.sum()) for *_,mark in rows)
  sz=fft.next_fast_len(side*3,real=True)
  spectra=np.stack([fft.rfft2(mark.astype(np.float32),s=(sz,sz)).conj() for *_,mark in rows])
  radii={row:round(.45*min(mark.shape)) for row,*_,mark in rows}

  # Dashes can be plotted at different intervals in the legend and on the plan.
  # Use a separate test only for glyphs consisting of many disconnected strokes.
  dotted=[(i,ax,ay,m) for i,_,_,ax,ay,m in rows if len(components(m))>=6]

  def broken(mask,x,y):
    possible=[]
    for row,ax,ay,mark in dotted:
      h,w=mark.shape
      pad=max(3,round(.15*min(w,h)))
      patch=mask[y-ay-pad:y-ay+h+pad,x-ax-pad:x-ax+w+pad]
      if patch.shape!=(h+2*pad,w+2*pad) or len(components(patch))<5:
        continue
      iy,ix=np.nonzero(patch)
      if (abs(np.ptp(ix)+1-w)>.2*w or abs(np.ptp(iy)+1-h)>.2*h or
          not .6*mark.sum()<=len(ix)<=1.6*mark.sum()):
        continue
      # Require both boundaries to agree within a small fraction of the span.
      target=np.pad(mark,pad)
      tol=max(1.5,.09*min(w,h))
      a=np.mean(ndimage.distance_transform_edt(~target)[patch]<=tol)
      b=np.mean(ndimage.distance_transform_edt(~patch)[target]<=tol)
      if min(a,b)>=.90:
        possible.append([row,x,y,round(float(min(a,b)),5)])
    return possible[0] if len(possible)==1 else None

  def measure(mask,rect):
    l,t,r,b=rect
    seeds=[]
    view=mask[t:b,l:r].copy()
    # Find islands without long straight rulings. Score on the untouched image.
    view[view.mean(1)>.30]=False
    view[:,view.mean(0)>.30]=False
    labels,n=ndimage.label(view,np.ones((3,3)))
    require(n<=100000,'dense view')
    for idx,(ys,xs) in enumerate(ndimage.find_objects(labels),1):
      w,h=xs.stop-xs.start,ys.stop-ys.start
      if not (.8*min_side<=max(w,h)<=2*side and min(w,h)>=2):
        continue
      x,y=l+xs.start,t+ys.start
      if (labels[ys,xs]==idx).sum()<max(.3*min_ink,.20*w*h):
        continue
      if max(w,h)>1.1*side and min(w,h)<.75*min_side:
        continue
      seeds.append((x+w//2,y+h//2,w,h))
    del labels, view
    require(len(seeds)<=600,'dense marks')
    hits=[]
    seen=set()
    for x,y,w,h in seeds:
      if (x//8,y//8) in seen:
        continue
      seen.add((x//8,y//8))
      ox,oy=x-sz//2,y-sz//2
      if ox<0 or oy<0 or ox+sz>mask.shape[1] or oy+sz>mask.shape[0]:
        continue
      roi=mask[oy:oy+sz,ox:ox+sz]
      corr=fft.irfft2(fft.rfft2(roi.astype(np.float32))*spectra,s=(sz,sz))
      cum=np.pad(roi,((1,0),(1,0))).cumsum(0,dtype=np.int32).cumsum(1,dtype=np.int32)
      for plane,(row,_,_,ax,ay,mark) in zip(corr,rows):
        mh,mw=mark.shape
        n=int(mark.sum())
        u,v=sz//2-ax,sz//2-ay
        span=max(w,h)//2+5
        i,j=max(0,u-span),max(0,v-span)
        a,d=min(sz-mw+1,u+span+1),min(sz-mh+1,v+span+1)
        match=plane[j:d,i:a]
        if match.max()<.54*n:
          continue
        pixels=(cum[j+mh:d+mh,i+mw:a+mw]+cum[j:d,i:a]-
                cum[j:d,i+mw:a+mw]-cum[j+mh:d+mh,i:a])
        dice=2*np.rint(match)/(pixels+n)
        if dice.max()<.85:
          continue
        # A single connected island can contain two touching copies of a mark.
        maxima=(dice>=.85)&(dice==ndimage.maximum_filter(dice,size=3))
        for m,k in zip(*np.nonzero(maxima)):
          score=float(dice[m,k])
          fx,fy=ox+i+int(k)+ax,oy+j+int(m)+ay
          if not (l<=fx<r and t<=fy<b):
            continue
          # Solid shapes often match a fragment of a large label or bar.
          if n>.92*mh*mw:
            px,py=fx-ax,fy-ay
            surround=mask[py-2:py+mh+2,px-2:px+mw+2]
            if surround.sum()-mask[py:py+mh,px:px+mw].sum()>.4*(mh+mw):
              continue
          hits.append((score,row,fx,fy))
          require(len(hits)<=2000,'dense peaks')
    kept=[]
    for s,i,x,y in sorted(hits,key=lambda z:(-z[0],z[1],z[3],z[2])):
      if any((x-a)**2+(y-b)**2<=min(radii[i],radii[j])**2 for j,a,b,_ in kept):
        continue
      kept.append([i,x,y,round(s,5)])
    pending=[]
    fragmented=[]
    for x,y,w,h in seeds:
      if max(w,h)<.58*side or max(w,h)>1.5*side or min(w,h)<.5*min_side:
        continue
      if any(abs(x-a)<.5*marks[j-1][3]+3 and abs(y-b)<.5*marks[j-1][4]+3 for j,a,b,_ in kept+fragmented):
        continue
      possible=broken(mask,x,y)
      if possible:
        fragmented.append(possible)
      elif min(w,h)>=.8*min_side:
        pending.append([x,y,w,h])
    require(len(kept)+len(fragmented)+len(pending)<=200,'too many candidates')
    return dict(region=rect,hits=sorted(kept,key=lambda h:(h[2],h[1])),
                fragmented=fragmented,review=pending)

  def page(path):
    mask=load(path)<100
    require(mask.shape==shape,'inconsistent sheet size')
    areas=regions(mask)
    return dict(size=list(shape[::-1]),legend=marks,
                views=[measure(mask,rect) for rect in areas])

  result={}
  for key,path in plans.items():
    try:
      result[key]=page(path)
    except (ValueError,OSError) as exc:
      result[key]=dict(views=[],error=str(exc)[:130])
  return result
