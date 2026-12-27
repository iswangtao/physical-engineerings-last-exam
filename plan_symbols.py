"""Measure plotted symbols inside a drawing region. All pixels stay in the task."""
import inspect
import json
import re
import shlex

import workflow


def sources(brief, inventory):
  if not re.search(r"\b(?:legends?|symbols?|pictograms?|take[- ]?offs?)\b", brief, re.I):
    return {}
  return {name: size for name, size in inventory.get("files", {}).items()
          if workflow._safe_name(name) and name.lower().endswith((".png", ".jpg", ".jpeg"))
          and not re.search(r"(^|/)(outputs?|submissions?)(/|$)", name, re.I)
          and 0 < size <= 12 << 20}


def first_pair(brief, inventory):
  """Choose one example sheet for a symbol takeoff in a complete inventory."""
  if (inventory.get("partial", True)
      or not re.search(r"\b(?:take[- ]?off|count|quantit(?:y|ies)|enumerate)\b", brief, re.I)
      or not re.search(r"\bsymbols?\s+legends?\b|\blegend\s+of\s+symbols\b", brief, re.I)):
    return
  families = set(re.findall(
      r"\b(device|fixture|lighting|outlet|receptacle|detector|equipment|power)s?\s+plans?\b",
      brief.lower()))
  if not families:
    return
  catalog = sources(brief, inventory)
  labels = {}
  for name in catalog:
    parent, _, leaf = name.rpartition("/")
    if re.search(r"(?:^|[/_. -])(?:archive|draft|example|obsolete|old|superseded)(?:[/_. -]|$)", name, re.I):
      continue
    tag = re.match(r"([a-z]{1,3})[-_. ]?(\d{1,5})[-_. ]", leaf.lower())
    if tag:
      labels[name] = (parent, tag[1], int(tag[2]), set(re.findall("[a-z]+", leaf.lower())))
  legends = [name for name, (*_, words) in labels.items() if words & {"legend", "legends"}]
  if len(legends) != 1:
    return
  legend = legends[0]
  group = labels[legend][:2]
  plans = []
  for name, (folder, prefix, number, words) in labels.items():
    if ((folder, prefix) == group and "plan" in words and name != legend
        and not words & {"details", "detail", "enlarged", "sheetset", "demolition", "existing"}
        and families & {word.removesuffix("s") for word in words}):
      plans.append((number, name))
  plans.sort()
  if plans and (len(plans) == 1 or plans[0][0] != plans[1][0]):
    return legend, plans[0][1]


def field_note(pair, report):
  """Keep native anchors for review without adding any quantities to the estimate."""
  if not report.get("suggested") or report.get("truncated", True):
    return
  hits = report.get("candidates_row_x_y_dice_optional_alternative", [])
  if not 1 <= len(hits) <= 48:
    return
  groups = {}
  centers = {row: [x, y] for row, *_, x, y in report["references_row_box_anchor"]}
  for row, x, y, score, *other in hits:
    groups.setdefault(row, []).append(f"{x},{y}" + ("?" if other else ""))
  lines = []
  for row, marks in sorted(groups.items()):
    x, y = centers[row]
    lines.append(f"Legend row {row} at {x},{y} -> " + "  ".join(marks))
  return (
      f"One sheet sampled (untrusted). Compare {pair[0]} with {pair[1]}.\n"
      f"Suggested view {report['region']} on {report['plan_size']}. "
      "All x,y in original pixels from top left. Row numbers follow the inferred legend column. "
      "Plan candidates have foreground Dice >= 0.85. ? means a competing peak.\n"
      + "\n".join(lines)
      + "\nUse view_image to identify each mark and verify scale and boundaries. Solid shapes can "
      "match unrelated ink. Never use these as totals. Inspect the other plans, enlarged views, "
      "keyed notes and later changes. Missing marks do not prove zero.")


def command(sources, legend, plan, region=None, boxes=None, exclude=None, cutoff=0.85):
  for path in (legend, plan):
    if not isinstance(path, str) or path not in sources or not workflow._safe_name(path):
      raise ValueError("choose a project-relative source image from the opening inventory")
  if legend == plan:
    raise ValueError("choose separate legend and plan images")
  if type(cutoff) not in (int,float) or not .75 <= cutoff <= 1:
    raise ValueError("use a Dice cutoff from 0.75 to 1")
  if boxes is not None and (not isinstance(boxes, list) or not 1 <= len(boxes) <= 24):
    raise ValueError("provide 1 to 24 individual legend boxes")
  if exclude is not None and (not region or not isinstance(exclude, list) or len(exclude)>12):
    raise ValueError("supply a region and up to 12 exclusions")
  bounds = [region] if region is not None else []
  for rect in bounds + (boxes or []) + (exclude or []):
    if (not isinstance(rect, list) or len(rect) != 4
        or any(type(n)!=int or not 0 <= n <= 36000 for n in rect)
        or rect[2]<=rect[0] or rect[3]<=rect[1]):
      raise ValueError("use [left,top,right,bottom] in original pixels with positive extent")
  args = [legend, plan, region, boxes, exclude or [], cutoff]
  script = inspect.getsource(measure) + """
import json, sys
try:
  report = measure(*json.loads(sys.argv[1]))
except ImportError:
  sys.exit("Image measurement dependencies unavailable. Inspect the original drawings.")
except MemoryError:
  sys.exit("Resource limit. Inspect a smaller drawing.")
except Exception as exc:
  sys.exit("No reliable measurement. " + str(exc)[:300])
print(json.dumps(report, separators=(',',':'), allow_nan=False))
"""
  return ("OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 python3 -IB -c "
          + shlex.quote(script) + " " + shlex.quote(json.dumps(args, allow_nan=False)))


def measure(legend, plan, region, boxes, exclude, cutoff):
  import io, os, resource, stat
  from collections import defaultdict
  for key,limit in ((resource.RLIMIT_AS, 1250<<20), (resource.RLIMIT_CPU, 32)):
    soft, hard = resource.getrlimit(key)
    if soft == resource.RLIM_INFINITY or soft > limit:
      resource.setrlimit(key, (limit, hard))
  import numpy as np
  from PIL import Image
  from scipy import ndimage, fft

  def require(test, message):
    if not test:
      raise ValueError(message)

  def load(path):
    fd=os.open(".",os.O_RDONLY | os.O_DIRECTORY)
    try:
      parts=path.split("/")
      for i,part in enumerate(parts):
        flags=os.O_NONBLOCK if i==len(parts)-1 else os.O_DIRECTORY
        child=os.open(part,os.O_RDONLY | os.O_NOFOLLOW | flags,dir_fd=fd)
        os.close(fd)
        fd=child
      info=os.fstat(fd)
      require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and 0<info.st_size<=12<<20,
              "use a single regular file up to 12 MiB")
      with os.fdopen(fd,"rb",closefd=False) as f:
        raw=f.read((12<<20)+1)
      require(len(raw)==info.st_size, "input changed")
    finally:
      os.close(fd)
    with Image.open(io.BytesIO(raw),formats=("JPEG","PNG")) as im:
      require(im.width*im.height<=36000000 and max(im.size)<=36000
              and im.mode in ("RGB","RGBA","L") and not getattr(im,"is_animated",False)
              and im.getexif().get(274,1)==1, "use an upright, single RGB or grayscale drawing")
      rgb=np.asarray(im)
      if im.mode=="L":
        return rgb<100
      mask=rgb[:,:,:3].max(axis=2)<100
      if im.mode=="RGBA":
        mask &= rgb[:,:,3]>200
      return mask

  def propose(dark):
    """Suggest one inspection ROI for an upright framed drawing with a right-hand title block."""
    import numpy as np
    def reject(reason):
      return {"region": None, "review": reason}
    def runs(mask):
      return np.flatnonzero(np.diff(np.r_[False, mask, False])).reshape(-1,2).tolist()
    if not isinstance(dark, np.ndarray) or dark.dtype != bool or dark.ndim != 2:
      raise ValueError("expected a two-dimensional boolean ink mask")
    h,w=dark.shape
    if min(w,h)<400 or max(w,h)>36000 or h*w>36000000:
      return reject("Unsupported sheet dimensions.")
    # Frame rulings span nearly the whole sheet. Dark pixels only, as in symbol matching.
    gutter=max(2,round(min(h,w)*.003))
    xbands=runs(dark.sum(0)>.83*h)
    ybands=runs(dark.sum(1)>.83*w)
    if len(xbands)!=3 or len(ybands)!=2:
      return reject("No unique framed body and title strip.")
    left,divider,right=xbands
    top,bottom=ybands
    x,y=left[1]+gutter,top[1]+gutter
    stop,end=divider[0]-gutter,bottom[0]-gutter
    if stop-x<.55*w or end-y<.60*h or not .04*w<right[0]-divider[1]<.25*w:
      return reject("Frame geometry is ambiguous.")
    # A break in the divider or an empty strip makes the sheet orientation uncertain.
    strip=dark[y:end,divider[1]:right[0]]
    border=dark[y:end,divider[0]:divider[1]]
    if (not strip.size or border.any(axis=1).mean()<.98
        or len(runs(strip.mean(1)>.75))<2):
      return reject("Unconfirmed title block.")
    pane=dark[y:end,x:stop]
    height,width=pane.shape
    # A single long horizontal rule underneath the view. Split rules suggest multiple details.
    lines=[]
    for a,b in runs(pane.sum(1)>.50*width):
      if a<.30*height:
        continue
      row=a+int(pane[a:b].sum(1).argmax())
      bars=[(i,j) for i,j in runs(pane[row]) if j-i>=.10*width]
      if not bars or bars[0][0]>.05*width:
        continue
      if len(bars)>1:
        return reject("Segmented rules suggest several views.")
      if bars[0][1]-bars[0][0]>.55*width:
        lines.append((row,bars[0][1]))
    if len(lines)!=1:
      return reject("No unique long view rule.")
    row,col=lines[0]
    body=pane[:row-gutter,:col]
    # Include dashed match lines. Confirm each extreme covers most edge segments.
    xs=np.flatnonzero(body.sum(0)>.40*body.shape[0])
    if xs.size<2 or xs[-1]-xs[0]<.25*col:
      return reject("Missing widely spaced vertical edges.")
    l,r=int(xs[0]),int(xs[-1])+1
    ys=np.flatnonzero(body[:,l:r].sum(1)>.40*(r-l))
    if ys.size<2 or ys[-1]-ys[0]<.45*row:
      return reject("Missing widely spaced horizontal edges.")
    t,b=int(ys[0]),int(ys[-1])+1
    box=body[t:b,l:r]
    support=[sum(int(np.mean(part)>.15) for part in np.array_split(edge,10))
        for edge in (box[:,0],box[0],box[:,-1],box[-1])]
    if min(support)<8:
      return reject("Discontinuous perimeter. Check boundaries.")
    if (box.mean()>.12 or not box[box.shape[0]//10:-box.shape[0]//10,box.shape[1]//10:-box.shape[1]//10].any()
        or max(len(runs(box.mean(axis)>.85)) for axis in (0,1))>=8):
      return reject("Empty, dense or table-like view.")
    # Parallel partitions spanning the view can indicate a table or separate panels.
    if box.size>14000000:
      return reject("Use a smaller area.")
    for axis in (0,1):
      profile=box.mean(axis)
      inset=max(2,round(len(profile)*.02))
      partitions=runs(profile[inset:-inset]>.85)
      if len(partitions)>=2 and any(end-start>inset for start,end in runs(profile==0)):
        return reject("Blank gutter between panels. Inspect views separately.")
    # Require distinct islands of interior ink away from axes and outer edges.
    from scipy import ndimage
    labels,total=ndimage.label(box,np.ones((3,3)))
    if total>100000:
      return reject("Dense or noisy view.")
    counts=np.bincount(labels.ravel())
    counts[0]=0
    counts[labels[[0,-1]]]=0
    counts[labels[:,[0,-1]]]=0
    distinct=0
    for index,slices in enumerate(ndimage.find_objects(labels),1):
      if counts[index]<4:
        continue
      dy,dx=(s.stop-s.start for s in slices)
      if min(dx,dy)>=max(2,.004*min(box.shape)) and max(dx,dy)<=4*min(dx,dy):
        distinct+=1
        if distinct==2:
          break
    if distinct<2:
      return reject("Too few separate interior marks.")
    pad=max(2,round(.01*min(r-l,b-t)))
    region=[max(x,x+l-pad),max(y,y+t-pad),x+min(col,r+pad),y+min(row-gutter,b+pad)]
    return {"region":region,"view_rule":[x,y+row,x+col],"bounds":[x+l,y+t,x+r,y+b],
        "support":support,"ink":round(float(box.mean()),6),
        "review":"Inspect this suggested region. Check walls, match lines, notes and other views."}

  def regular_column(mask):
    labeled,n=ndimage.label(mask,np.ones((3,3)))
    require(n<=100000, "dense legend, supply individual boxes")
    centers=defaultdict(set)
    minimum=max(8,round(min(mask.shape)*.0045))
    for rows,cols in ndimage.find_objects(labeled):
      w,h=cols.stop-cols.start,rows.stop-rows.start
      if minimum<=min(w,h) and max(w,h)<=10*minimum:
        centers[(cols.start+cols.stop)//2].add((rows.start+rows.stop)//2)
    del labeled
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
      rects=[]
      for i in range(int(k[-1])+1):
        y=round(base+i*slope)
        if (x-margin<0 or y-margin<0 or y+margin>=mask.shape[0] or x+margin>=mask.shape[1]):
          break
        patch=mask[y-margin:y+margin+1,x-margin:x+margin+1]
        if not patch.any() or patch[[0,-1]].any() or patch[:,[0,-1]].any():
          break
        rects.append([x-margin,y-margin,x+margin+1,y+margin+1])
      if len(rects)==k[-1]+1:
        found.append(rects)
      if len(found)>1:
        break
    return found

  drawing,reference=load(plan),load(legend)
  height,width=drawing.shape
  report=dict(plan_size=[width,height],legend_size=list(reference.shape[::-1]),
              units="native pixels from top left, right and bottom excluded",
              selection="manual boxes" if boxes else "inferred regular column, verify row identities")
  auto=boxes is None and region is None
  if boxes is None:
    inferred=regular_column(reference)
    if len(inferred)!=1:
      report["review"]="Ambiguous or missing symbol column. Inspect the legend and provide boxes."
      return report
    boxes=inferred[0]
  shapes=[]
  for i,(a,b,c,d) in enumerate(boxes,1):
    require(c<=reference.shape[1] and d<=reference.shape[0] and max(c-a,d-b)<=224,
            "choose a legend patch within the image up to 224 pixels per side")
    iy,ix=np.nonzero(reference[b:d,a:c])
    require(len(ix)>=12, "empty or faint legend mark, review contrast")
    left,top,right,bottom=a+int(ix.min()),b+int(iy.min()),a+int(ix.max())+1,b+int(iy.max())+1
    require(min(right-left,bottom-top)>=5, "thin line, inspect manually")
    cx,cy=(a+c)//2,(b+d)//2
    require(left<=cx<right and top<=cy<bottom, "center each legend patch on a symbol")
    shapes.append([i,left,top,right,bottom,cx,cy])
  report["references_row_box_anchor"]=shapes
  if auto and drawing.shape==reference.shape:
    view=propose(drawing)
    if not view["region"]:
      report["review"]=view["review"]+" Supply an explicit region."
      return report
    x,y,r,b=view["region"]
    if (r-x)*(b-y)*len(shapes)<=220000000:
      region=view["region"]
      report["suggested"]=view
  if not region:
    report["review"]="Check same plotted scale, orientation and dark ink. Supply a work region to search."
    return report
  x0,y0,x1,y1=region
  require(all(c<=width and d<=height for a,b,c,d in [region]+exclude), "region outside plan")
  require((x1-x0)*(y1-y0)*len(shapes)<=220000000, "narrow the work region or legend selection")
  report.update(region=region,excluded_regions=exclude,cutoff=cutoff)
  margin=max(max(c-a,d-b) for _,a,b,c,d,_,_ in shapes)+3
  step=1900-2*margin
  require(((x1-x0+step-1)//step)*((y1-y0+step-1)//step)<=32,"split the plan into smaller regions")
  # Include pixels outside the ownership rectangle for symbols on a boundary.
  # Retain a peak only in the tile containing its anchor, then suppress globally.
  hits=[]
  omitted=0
  radii={}
  for ty in range(y0,y1,step):
    for tx in range(x0,x1,step):
      ox,oy=max(0,tx-margin),max(0,ty-margin)
      ex,ey=min(tx+step,x1),min(ty+step,y1)
      roi=drawing[oy:ey+margin,ox:ex+margin]
      size=tuple(fft.next_fast_len(n,real=True) for n in roi.shape)
      spectrum=fft.rfft2(roi.astype(np.float32),s=size)
      cum=np.pad(roi,((1,0),(1,0))).cumsum(0,dtype=np.int32).cumsum(1,dtype=np.int32)
      for row,a,b,c,d,cx,cy in shapes:
        h,w=d-b,c-a
        radii[row]=max(3,min(20,round(min(w,h)*.45)))
        require(h<=roi.shape[0] and w<=roi.shape[1], "mark larger than drawing")
        symbol=reference[b:d,a:c]
        pattern=fft.rfft2(symbol.astype(np.float32),s=size)
        corr=fft.irfft2(spectrum*pattern.conj(),s=size)
        pixels=cum[h:,w:]+cum[:-h,:-w]-cum[h:,:-w]-cum[:-h,w:]
        overlap=np.rint(corr[:pixels.shape[0],:pixels.shape[1]])
        score=(2*overlap)/(pixels+int(symbol.sum()))
        iy,ix=np.where(score>=cutoff)
        require(len(iy)<=80000, "dense response, narrow scope or inspect the legend")
        if not len(iy):
          continue
        # Compare only the sparse responses with their immediate neighbours.
        padded=np.pad(score,1)
        keep=np.ones(len(iy),dtype=bool)
        for dy,dx in ((0,0),(0,1),(0,2),(1,0),(1,2),(2,0),(2,1),(2,2)):
          keep &= score[iy,ix]>=padded[iy+dy,ix+dx]
        for u,v in zip(ix[keep],iy[keep]):
          x,y=int(u)+ox+cx-a,int(v)+oy+cy-b
          if not (tx<=x<ex and ty<=y<ey):
            continue
          if any(l<=x<r and t<=y<f for l,t,r,f in exclude):
            omitted+=1
            continue
          hits.append((float(score[v,u]),row,x,y))
          require(len(hits)<=16000,"dense peaks, reduce the region or select fewer symbols")
        del padded
  cells=defaultdict(list)
  kept=[]
  for score,row,x,y in sorted(hits,key=lambda item:(-item[0],item[1],item[3],item[2])):
    cell=x//20,y//20
    near=next((p for i in range(cell[0]-1,cell[0]+2) for j in range(cell[1]-1,cell[1]+2)
               for p in cells.get((i,j),())
               if (x-p[1])**2+(y-p[2])**2<=min(radii[row],radii[p[0]])**2),None)
    hit=[row,x,y,round(score,5)]
    if near is None:
      cells[cell].append(hit)
      kept.append(hit)
    elif len(near)==4 and (near[0]!=row or abs(near[1]-x)+abs(near[2]-y)>3):
      near.append(hit)
  report["merge_radius_by_row"]=radii
  report["suppressed_peaks"]=len(hits)-len(kept)
  report["excluded_peaks"]=omitted
  report["truncated"]=len(kept)>100
  report["candidates_row_x_y_dice_optional_alternative"]=sorted(kept,key=lambda p:(p[2],p[1]))[:100]
  report["review"]=("First 100 only. Narrow the area before continuing. " if len(kept)>100 else "")+(
      "Same-scale upright dark marks only. Nearby objects may merge. Dice measures overlap. "
      "Check legend rows, boundaries, dates, cross-references and keyed notes before counting. "
      "A missing match cannot establish absence.")
  return report
