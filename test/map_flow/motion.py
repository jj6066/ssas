"""Display-only observed displacement arrows; no pose or speed calculation."""
import math

def enrich(frames,fps,scale,cfg):
 history={};last_heading={};window=max(1,round(fps*cfg['trail_seconds']))
 for f,rows in enumerate(frames):
  for row in rows:
   vid,x,y=row[:3];samples=history.get(vid,[])
   if samples and samples[-1][0]!=f-1:samples=[];last_heading.pop(vid,None)
   samples=[p for p in samples if p[0]>=f-window]+[(f,x,y)];history[vid]=samples
   dx=x-samples[0][1];dy=y-samples[0][2]
   if math.hypot(dx,dy)>=cfg['minimum_displacement_m']*scale:last_heading[vid]=math.atan2(dy,dx)
   row.extend([last_heading.get(vid),[[p[1],p[2]] for p in samples]])
