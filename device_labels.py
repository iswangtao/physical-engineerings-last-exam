"""Check short printed type identifiers against the scheduled vocabulary."""


def identify(mask,anchors,marks):
  import importlib.util
  from pathlib import Path
  import numpy as np
  from PIL import ImageFont

  def runs(profile):
    return np.flatnonzero(np.diff(np.r_[False,profile,False])).reshape(-1,2)

  def crop(a):
    y,x=np.nonzero(a)
    if len(x):
      return a[y.min():y.max()+1,x.min():x.max()+1]

  def normalize(a):
    y,x=a.shape
    return a[np.ix_(((np.arange(28)+.5)/28*y).astype(int),
                    ((np.arange(22)+.5)/22*x).astype(int))],x/y

  def compare(ref,ink):
    (ref,r),(ink,t)=ref,ink
    return float(2*(ref&ink).sum()/(ref.sum()+ink.sum()) - .22*abs(r-t))

  if (not 4<=len(anchors)<=32 or not 1<=len(marks)<=100
      or any(not name.isalnum() or not 1<=len(name)<=5 for name in marks)):
    return {}
  pitch=float(np.median(np.diff([row[2] for row in anchors])))
  if not 30<=pitch<=240:
    return {}
  letters={}
  for row,x,y,w,h in anchors:
    r=round(pitch*.30)
    l=x+max(w//2+3,round(pitch*.35))
    patch=mask[max(y-r,0):y+r,l:l+round(pitch*2.7)]
    segments=[]
    for i,j in runs(patch.any(0)):
      if not segments and i>pitch*1.2:
        break
      if segments and i-segments[-1][1]>pitch*.16:
        break
      segments.append((i,j))
    shapes=[crop(patch[:,a:b]) for a,b in segments]
    if not 1<=len(shapes)<=5 or not all(.09*pitch<=m.shape[0]<=.5*pitch for m in shapes):
      continue
    letters[row]=[normalize(m) for m in shapes]
  if not letters:
    return {}
  path=Path(importlib.util.find_spec("matplotlib").origin).parent/"mpl-data"/"fonts"/"ttf"
  alphabet=sorted(set("".join(marks)))
  banks=[]
  for face in ("DejaVuSans","DejaVuSans-Bold","DejaVuSansMono"):
    for size in (21,25,30,38):
      font=ImageFont.truetype(str(path/(face+".ttf")),size)
      prototypes={}
      for char in alphabet:
        glyph=font.getmask(char,mode="L")
        raw=np.array(glyph,dtype=np.uint8).reshape(glyph.size[::-1])
        prototypes[char]=normalize(crop(raw>132))
      banks.append(prototypes)
  scores={}
  matrix=[]
  for row,group in letters.items():
    candidates=[]
    for name in marks:
      if len(name)!=len(group):
        continue
      options=[[compare(ref[c],im) for c,im in zip(name,group)] for ref in banks]
      fit=max(options,key=sum)
      candidates.append((sum(fit)/len(fit),name,min(fit)))
    costs={m:v for v,m,low in candidates}
    matrix.append([costs.get(m,0.) for m in marks])
    candidates.sort(reverse=True)
    if len(candidates)>=2:
      (best,name,low),(second,other,_)=candidates[:2]
      scores[row]=dict(mark=name,fit=round(best,4),minimum=round(low,4),
                       margin=round(best-second,4),alternate=other)
  if len(marks)==len(letters)==len(anchors)==len(scores):
    from scipy.optimize import linear_sum_assignment
    table=np.asarray(matrix)
    rows,assignment=linear_sum_assignment(table,maximize=True)
    total=table[rows,assignment].sum()
    for i,row in enumerate(letters):
      j=assignment[i]
      v=table[i,j]
      if v<.67 or v<table[i].max()-.04:
        continue
      alt=table.copy()
      alt[i,j]=0.
      diff=total-alt[linear_sum_assignment(alt,maximize=True)].sum()
      if diff>=.015:
        scores[row].update(unique=marks[j],merit=round(float(v),4),gap=round(float(diff),4))
  return scores
