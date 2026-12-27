def locate(partition,plans,survey,find_gaps=None,tags=None):
  """Match upright plan margins to a partition sheet. No semantic wall names are inferred."""
  import io, os, stat
  from collections import Counter
  from statistics import median
  import numpy as np
  from PIL import Image, ImageChops
  from scipy import ndimage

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
      require(im.mode!='L','colour grid lettering needed')
      r,b=im.getchannel('R'),im.getchannel('B')
      tint=ImageChops.subtract(b,r).point(lambda c:255 if c>14 else 0)
      layer=ImageChops.lighter(ImageChops.lighter(r,b),im.getchannel('G'))
      if im.mode=='RGBA':
        layer.paste(255,mask=im.getchannel('A').point(lambda v: 255 if v<=200 else 0))
      ink=np.asarray(layer)
      return ink,(np.asarray(tint)>0)&(ink>115)&(ink<205)

  def runs(mask):
    return np.flatnonzero(np.diff(np.r_[False,mask,False])).reshape(-1,2).tolist()

  def letters(mask,l,t,r,b):
    l,t=max(0,l),max(0,t)
    block=mask[t:b,l:r]
    results=[]
    for u,v in runs(block.any(1)):
      if not 9<=v-u<=40: continue
      rows=block[u:v]
      for i,j in runs(ndimage.maximum_filter1d(rows.any(0),size=9)):
        w=j-i
        if not 11<=w<=80: continue
        roi=rows[:,i:j]
        ys,xs=np.nonzero(roi)
        if len(ys)<20:continue
        a,b=int(xs.min()),int(xs.max())+1
        results.append([l+i+(a+b)//2,t+(u+v)//2,roi[:,a:b].copy()])
    return results


  def centers(lines,off):
    return [off+(a+b-1)/2 for a,b in lines]

  def squares(img,l,t):
    mask=ndimage.minimum_filter((img>=166)&(img<=205),size=5)
    def project(ax,start):
      n=mask.sum(ax)
      if n.max()<10:return []
      blocks=runs(n>.5*n.max())
      if len(blocks)>40:return []
      return centers([(a,b) for a,b in blocks if 10<=b-a<.24*len(n)],start)
    return project(0,l),project(1,t),mask

  def reference(img):
    dark=img<90
    xs,ys=(runs(dark.mean(i)>.83) for i in (0,1))
    require(len(xs) in (2,3) and len(ys)==2,'frame')
    l,t,r,b=xs[0][1],ys[0][1],xs[1][0],ys[1][0]
    pane=dark[t:b,l:r]
    limit=.03*min(pane.shape)
    def pairs(a,p):
      lines=runs(a.mean(0)>p)
      require(len(lines)<=32,'dense rulings')
      pairs=[]
      for i,j in zip(lines,lines[1:]):
        gap=j[0]-i[1]
        if not 6<=gap<limit:continue
        band=a[:,i[1]:j[0]]
        if band.mean()<.11:
          kind='plain'
        else:
          # Continuity along one or both diagonal directions.
          def diagonal(z):
            flank=z[:-5,:-5]
            return (flank & z[5:,5:]).sum()>.4*flank.sum()
          kind=('?','diagonal','cross')[int(diagonal(band))+int(diagonal(band[:,::-1]))]
        pairs.append((i,j,kind))
      return pairs
    yp=pairs(pane.T,.4)
    require(2<=len(yp)<=12,'north and south wall pairs')
    y0,y1=yp[0][0][0],yp[-1][1][1]
    xp=pairs(pane[y0:y1],.60)
    require(2<=len(xp)<=12,'west and east wall pairs')
    x0,x1=xp[0][0][0],xp[-1][1][1]
    require(min(x1-x0,y1-y0)>.30*min(pane.shape),'small enclosure')
    walls={}
    def edges(pairs,axis,start):
      out=[]
      for n,(a,b,kind) in enumerate(pairs,1):
        m=centers([a,b],start)
        walls[axis+str(n)]=[sum(m)/2,kind]
        out.extend(m)
      return out
    xv,yv=edges(xp,'X',l),edges(yp,'Y',t)
    l,t,r,b=l+x0,t+y0,l+x1,t+y1
    field=img[t:b,l:r]
    xx,yy,mask=squares(field,l,t)
    for a in (xx,yy):
      require(2<=len(a)<=20 and max(np.diff(a))<min(np.diff(a))*1.04,'irregular axes')
    for x in xx:
      for y in yy:
        i,j=round(x-l),round(y-t)
        require(mask[max(0,j-12):j+12,max(0,i-12):i+12].mean()>.55,'uncertain column')
    return walls,xv,yv,xx,yy,(l,t,r,b)

  def stipple(field):
    labels,n=ndimage.label(field<90,np.ones((3,3)))
    if not 60<=n<=80000:return None
    boxes=ndimage.find_objects(labels)
    sizes=Counter((x.stop-x.start,y.stop-y.start) for y,x in boxes)
    (w,h),repeat=sizes.most_common(1)[0]
    if repeat<60 or min(w,h)<3 or max(w,h)>.01*min(field.shape) or abs(w-h)>1:return None
    dots=np.zeros_like(field,dtype='uint8')
    for y,x in boxes:
      if abs(y.stop-y.start-h)<=1 and abs(x.stop-x.start-w)<=1:
        dots[(y.start+y.stop)//2,(x.start+x.stop)//2]=1
    return dots,max(w,h)

  def label_set(blue,edge,top,bottom):
    g=max(25,int(min(blue.shape)*.018))
    labels=letters(blue,round(edge)-g,top-g,round(edge)-3,bottom+g)
    require(len(labels)<=80,'margin clutter')
    return [(y,p) for x,y,p in labels if p.shape[1]>=8 and edge-x>=.7*p.shape[1]]

  def match(a,b):
    if abs(a.shape[1]-b.shape[1])>4 or abs(a.shape[0]-b.shape[0])>3:return 0.
    h,w=b.shape
    p=np.pad(a,((3,3+max(0,h-len(a))),(3,3+max(0,w-a.shape[1]))))
    from numpy.lib.stride_tricks import sliding_window_view
    windows=sliding_window_view(p,(h,w))[:7,:7]
    return float(2*(windows&b).sum((2,3)).max()/(a.sum()+b.sum()))

  def identify(img,blue,area):
    l,t,r,b=area
    require(0<=l<r<=img.shape[1] and 0<=t<b<=img.shape[0],'bounds')
    field=img[t:b,l:r]
    dark=field<90
    xs,ys=(centers(runs(dark.mean(i)>.6),base) for i,base in ((0,l),(1,t)))
    require(2<=len(xs)<=32 and len(ys)<=32,'long vertical lines')
    sides=[]
    for end,orient in ((0,1),(-1,-1)):
      x=xs[end]
      jump=abs(x-xs[end+orient])
      if abs(x-(l if orient==1 else r))>.21*(r-l):continue
      if 4<=jump<=.09*(r-l):
        sides.append((end,x,jump,jump/abs(xv[end+orient]-xv[end])))
    require(sides,'no side pair')
    end,x,jump,coarse=sides[0]
    require(.2<coarse<12,'unusable scale')
    rows=label_set(blue,x if end==0 else l,t,b)
    horizontal=[]
    if len(ys)>=2:
      for k,step in ((0,1),(-1,-1)):
        span=abs(ys[k]-ys[k+step])
        if abs(span/abs(yv[k]-yv[k+step])/coarse-1)<.10:
          horizontal.append((ys[k],yv[k]))
    if not horizontal:return x,xv[end],jump,rows,None
    # A corner identifies both axes. Verify scale with gray column centres.
    y,yr=horizontal[0]
    cols,levels,_=squares(field,l,t)
    samples=[]
    for observed,ref,a,c in ((cols,xx,x,xv[end]),(levels,yy,y,yr)):
      for p in observed:
        nearest=[q for q in ref if .88<(p-a)/(q-c)/coarse<1.12]
        if len(nearest)==1:samples.append((p-a)/(nearest[0]-c))
    if len(sides)==2:
      samples.append((xs[-1]-xs[0])/(xv[-1]-xv[0]))
    if len(horizontal)==2:
      samples.append((ys[-1]-ys[0])/(yv[-1]-yv[0]))
    if len(samples)<2:return x,xv[end],jump,rows,None
    require(max(samples)<1.015*min(samples),'column scale mismatch')
    ratio=median(samples)
    return x,xv[end],jump,rows,(ratio,y,yr)

  def register(rows):
    anchors=[]
    for y,p in rows:
      scores=sorted(((match(p,q),k) for k,q in labels.items()),reverse=True)
      if len(scores)>=2 and scores[0][0]>=.765 and scores[0][0]-scores[1][0]>.08:
        anchors.append((y,scores[0][1]))
    return anchors

  def evidence(i,j,guard):
    if stip is None:return '?'
    dots,diameter=stip
    x,y=round(i-l),round(j-t)
    half=round(4.5*diameter)
    if not (0<=x<dots.shape[1] and 0<=y<dots.shape[0]):return '?'
    local=dots[max(0,y-half):y+half+1,max(0,x-half):x+half+1]
    if local.sum()>=6:return '+'
    reach=half+guard
    if dots[max(0,y-reach):y+reach+1,max(0,x-reach):x+reach+1].any():return '?'
    return '-'

  def mapped(i,j,guard,flags):
    if not (l<=i<r and t<=j<b):
      flags.append('outside')
      return '?','?','?'
    letter='ABCDEFGHJKLMNPQRSTUVWXYZ'[sum(i>v for v in xx)]
    bay=letter+str(1+sum(j<v for v in yy))
    if any(abs(i-x)<=guard for x in xx) or any(abs(j-y)<=guard for y in yy):
      flags.append('axis')
      # The symbol is present even when its bay is uncertain.
      # Place a near-axis centre on the west or south side and flag it for review.
      letter='ABCDEFGHJKLMNPQRSTUVWXYZ'[sum(i>v+guard for v in xx)]
      bay=letter+str(1+sum(j<v-guard for v in yy))
    close=sorted((abs((i if k[0]=='X' else j)-pos),k) for k,(pos,kind) in walls.items())
    wall=close[0][1]
    if close[1][0]-close[0][0]<=2*guard:
      flags.append('tie')
      wall='?'
    return bay,wall,evidence(i,j,guard)

  def produce(view,transform):
    entries=[]
    for group in ('hits','fragmented'):
      for row,x,y,*_ in view.get(group,[]):
        flags=['frag'] if group=='fragmented' else []
        if transform is None:
          bay=wall=dots='?'
          flags.append('unmapped')
        else:
          a,c,scale,d,e,quality=transform
          i,j=c+(x-a)/scale,e+(y-d)/scale
          guard=5 if quality=='single' else 3
          bay,wall,dots=mapped(i,j,guard,flags)
          if dots=='-' and any(x0+guard<=i-l<x1-guard and y0+guard<=j-t<y1-guard
                               for x0,y0,x1,y1 in gaps):
            flags.append('damp-label')
        entries.append([row,x,y,bay,wall,dots,','.join(flags)])
    item=dict(quality=transform[-1] if transform else '?',hits=entries)
    if transform:
      a,c,scale,d,e,quality=transform
      left,top,right,bottom=view["region"]
      item["bounds"]=[round(float(q),2) for q in (c+(left-a)/scale,e+(top-d)/scale,
                                                  c+(right-a)/scale,e+(bottom-d)/scale)]
    return item

  require(isinstance(plans,dict) and len(plans)<=16 and isinstance(survey,dict),'plan count')
  ink,blue=load(partition)
  walls,xv,yv,xx,yy,(l,t,r,b)=reference(ink)
  stip=stipple(ink[t:b,l:r])
  gaps=[]
  if stip and find_gaps and tags:
    try:
      gaps=find_gaps(ink[t:b,l:r],stip,[v-l for v in xv],[v-t for v in yv],
                     [(x-l,y-t) for x,y in tags])
    except (TypeError,ValueError,ArithmeticError,IndexError):
      gaps=[]
  labels={y:p for y,p in label_set(blue,xv[0],t,b) if t-5<=y<=b+5}
  del ink,blue
  # A registered full view can supply row marks occluded on the partition plan.
  data={}
  for key,path in plans.items():
    views=survey.get(key,{}).get('views',[])
    if not views:
      data[key]=[]
      continue
    require(len(views)<=30 and sum(len(v.get('hits',[]))+len(v.get('fragmented',[])) for v in views)<=800,'view capacity')
    data[key]=[None]*len(views)
    try:
      ink,blue=load(path)
    except (ValueError,OSError):
      continue
    for index,view in enumerate(views):
      try:
        info=identify(ink,blue,view['region'])
      except ValueError:
        continue
      data[key][index]=info
      x,xr,jump,rows,corner=info
      if corner and abs(corner[0]-1)<.002 and abs(corner[2]-corner[1])<=1 and len(register(rows))>=4:
        for y,p in rows:
          if t-5<=y<=b+5 and all(abs(y-z)>8 for z in labels):
            labels[y]=p
    del ink,blue
  # A damaged or partly missing row-label bank can make a nearby numeral
  # appear to be the only match. Do not extrapolate from one label then.
  steps=np.diff(sorted(labels))
  complete=(len(steps)>=3 and min(steps)>0 and max(steps)<=1.05*min(steps))
  result={}
  for key,info in data.items():
    views=survey.get(key,{}).get('views',[])
    fits=[None]*len(info)
    shared=[]
    single=[]
    for n,item in enumerate(info):
      if not item:continue
      x,xr,jump,rows,corner=item
      if corner:
        fits[n]=(x,xr,*corner,'multi')
        continue
      anchors=register(rows)
      if not anchors:continue
      y,yr=anchors[0]
      if len(anchors)==1:
        if complete:single.append((n,x,xr,jump,y,yr))
        continue
      last,lastref=anchors[-1]
      if lastref<=yr:continue
      scale=(last-y)/(lastref-yr)
      span=xv[1]-xv[0] if xr==xv[0] else xv[-1]-xv[-2]
      if not .90<jump/span/scale<1.10:continue
      if any(abs((a-y)/scale-(c-yr))>3 for a,c in anchors):continue
      fits[n]=(x,xr,scale,y,yr,'multi')
      shared.append((jump,scale))
    # Borrow scale only across equal wall thicknesses on this very sheet.
    for n,x,xr,jump,y,yr in single:
      candidates=[s for j,s in shared if abs(j-jump)<=1]
      if candidates and max(candidates)<=1.005*min(candidates):
        fits[n]=(x,xr,median(candidates),y,yr,'single')
    result[key]=[produce(v,h) for v,h in zip(views,fits)]
  return dict(walls=walls,axes=dict(x=xx,y=yy),sheets=result,frame=[l,t,r,b])
