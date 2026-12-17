"""Rectify the four calibrated corners for display; keep stored geography unchanged."""
import copy,math,re,xml.etree.ElementTree as ET
import numpy as np
NS='http://www.w3.org/2000/svg'

def orient(svg,roi,width,height,frames,alignment):
 points=np.array(roi);far=points[:2].mean(axis=0);near=points[2:].mean(axis=0)
 vector=far-near;bearing=math.degrees(math.atan2(vector[0],-vector[1]))%360
 scale=alignment['display']['scale'];rw=alignment['observed_width_m']*scale;rh=alignment['observed_length_m']*scale
 target=np.array([[0,0],[rw,0],[rw,rh],[0,rh]])
 A=[];b=[]
 for (x,y),(u,v) in zip(points,target):
  A.extend([[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]]);b.extend([u,v])
 H=np.append(np.linalg.solve(A,b),1).reshape(3,3)
 def project(p,m):
  q=m@np.array([*p,1]);return q[:2]/q[2]
 corners=np.array([[0,0],[width,0],[width,height],[0,height]])
 denominators=np.c_[corners,np.ones(4)]@H[2];assert np.all(denominators>0) or np.all(denominators<0),'Projective horizon crosses map'
 bounds=np.array([project(p,H) for p in corners]);offset=-bounds.min(axis=0);H=np.array([[1,0,offset[0]],[0,1,offset[1]],[0,0,1]])@H
 size=bounds.max(axis=0)-bounds.min(axis=0)
 def xy(p):return project(p,H).tolist()
 original=ET.fromstring(svg);root=ET.Element(f'{{{NS}}}svg',{'font-family':'Noto Sans CJK TC,sans-serif','viewBox':f'0 0 {size[0]} {size[1]}','width':str(size[0]),'height':str(size[1])})
 ET.SubElement(root,f'{{{NS}}}rect',{'width':'100%','height':'100%','fill':'white'})
 defs=ET.SubElement(root,f'{{{NS}}}defs')
 for item in original.iter(f'{{{NS}}}clipPath'):defs.append(copy.deepcopy(item))
 scene=next(e for e in original.iter() if e.get('clip-path')=='url(#viewport)');root.append(copy.deepcopy(scene))
 number=r'[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?'
 for element in root.iter():
  if element.tag==f'{{{NS}}}path':
   tokens=re.findall('[A-Za-z]|'+number,element.get('d',''));result=[];i=0
   while i<len(tokens):
    token=tokens[i];i+=1
    if token in ('M','L'):result.append(token)
    elif token in ('Z','z'):result.append('Z');continue
    else:raise ValueError('Unexpected map path command '+token)
    while i<len(tokens) and not tokens[i].isalpha():
     x,y=xy([float(tokens[i]),float(tokens[i+1])]);result.append(f'{x:.8f},{y:.8f}');i+=2
   element.set('d',' '.join(result))
  if element.tag==f'{{{NS}}}text':
   values=[float(v) for v in re.findall(number,element.get('transform',''))]
   if len(values)==3:
    x,y,angle=values;q=np.array(xy([x,y]));r=np.array(xy([x+math.cos(math.radians(angle)),y+math.sin(math.radians(angle))]));a=math.degrees(math.atan2(*(r-q)[::-1]));a=(a+90)%180-90
    element.set('transform',f'translate({q[0]} {q[1]}) rotate({a})')
 new_roi=[xy(p) for p in points]
 g=ET.SubElement(root,f'{{{NS}}}g',{'id':'observed-region'})
 ET.SubElement(g,f'{{{NS}}}polygon',{'points':' '.join(f'{x},{y}' for x,y in new_roi),'fill':'#0089c7','fill-opacity':'.06','stroke':'#0089c7','stroke-width':'1.5','stroke-dasharray':'5 4'})
 for name,pair in [('遠端',(0,1)),('近端',(2,3))]:
  q=np.mean([new_roi[i] for i in pair],axis=0);ET.SubElement(g,f'{{{NS}}}text',{'x':str(q[0]),'y':str(q[1]-8),'font-size':'11','fill':'#007eab','text-anchor':'middle'}).text=name
 for rows in frames:
  for row in rows:
   old=np.array(row[1:3]);q=np.array(xy(old))
   if row[6] is not None:
    direction=np.array(xy(old+np.array([math.cos(row[6]),math.sin(row[6])])))-q;row[6]=math.atan2(direction[1],direction[0])
   row[1:3]=q.tolist();row[7]=[xy(p) for p in row[7]]
 return ET.tostring(root,encoding='unicode'),new_roi,float(size[0]),float(size[1]),dict(matrix=H.tolist(),road_bearing_degrees=bearing,reverse_bearing_degrees=(bearing+180)%360,orientation='far_up_near_down',transform='Common four-corner projective rectification for background, ROI, tracks and arrows; display only',rectangle_width=rw,rectangle_height=rh)
