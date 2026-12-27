def text_gaps(field, stip, xedges, yedges, anchors=None):
  """Review boxes in field pixels (half-open). Same origin for wall faces and optional DAMP tags."""
  import numpy as np
  if not stip or len(xedges)%2 or len(xedges)>64:
    return []
  dots,d=stip
  if dots.shape!=field.shape or not 3<=d<=24:
    return []
  result=[]
  def runs(profile):
    return np.flatnonzero(np.diff(np.r_[False,profile,False])).reshape(-1,2)

  for west,east in zip(xedges[1::2],xedges[2::2]):
    # A narrow bay must be bounded by independent wall faces on both sides.
    a,b=round(west+d/2),round(east-d/2)
    if not (0<=a<b<=dots.shape[1] and 9*d<=b-a<=100*d):
      continue
    band=dots[:,a:b]
    groups=runs(band.any(1))
    if len(groups)<6 or len(groups)>1500:
      continue
    heights=groups.mean(1)-.5
    for n in np.flatnonzero((np.diff(heights)>7*d)&(np.diff(heights)<32*d)):
      if n<2 or n+3>=len(groups):
        continue
      ys=heights[n-2:n+4]
      if any(ys[0]<=v<=ys[-1] for v in yedges):
        continue
      steps=np.diff(ys)
      pitch=np.median(steps[[0,1,3,4]])
      if (not 1.5*d<=pitch<=4*d or max(abs(steps[[0,1,3,4]]-pitch))>.16*pitch
          or abs(steps[2]/pitch-round(steps[2]/pitch))>.2):
        continue
      points=[np.flatnonzero(band[t:u].any(0)) for t,u in groups[n-2:n+4]]
      if any(len(r)<5 or max(r[0],b-a-r[-1])>1.6*pitch
             or np.max(abs(np.diff(r)-pitch))>.19*pitch for r in points):
        continue
      # The first row below the gap must continue the stagger of the same lattice.
      periods=round(steps[2]/pitch)
      phase=(points[3][0]-points[2][0])/pitch-periods*.5
      if abs(phase-round(phase))>.20:
        continue
      x0=a+max(int(r[0]) for r in points)
      x1=a+min(int(r[-1]) for r in points)+1
      y0,y1=round(ys[2]+d),round(ys[3]-d)
      if anchors is not None and not any(a<=x<b and y0<=y<y1 for x,y in anchors):
        continue
      ink=field[y0:y1,a:b]<165
      if (ink.mean(1).max()>.8 or ink.mean(0).max()>.7
          or any(np.convolve(row,np.ones(round(.61*(b-a)),dtype='int32'),'valid').max()
                 >=round(.61*(b-a)) for row in ink if row.mean()>.6)):
        continue
      lines=runs(ink.any(1))
      if not 2<=len(lines)<=5:
        continue
      h=lines[:,1]-lines[:,0]
      if not (2*d<=min(h) and max(h)<=min(6*d,1.25*min(h))):
        continue
      # Several comparable text bands and separate glyphs, not a blank break.
      if any(len(runs(ink[t:u].any(0)))<3 or not .04<ink[t:u].mean()<.46 for t,u in lines):
        continue
      if len(lines)>2 and np.ptp(np.diff(lines[:,0]))>d:
        continue
      result.append([x0,int(y0),x1,int(y1)])
  return result
