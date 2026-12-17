import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'aerialdata'))
import cv2,numpy as np
from geocord import RoadTransformation
c=json.load(open(sys.argv[1]));ip=[(c['image'][k]['x'],c['image'][k]['y']) for k in ('lt','rt','rb','lb')];gp=[(c['geo'][k]['latitude'],c['geo'][k]['longitude']) for k in ('lte','rte','rbe','lbe')];tr=RoadTransformation.from_control_points(ip,gp)
cap=cv2.VideoCapture(c['video']);fps=cap.get(cv2.CAP_PROP_FPS);ims=[]
for t in np.linspace(0,c['duration_seconds']-1,15):
 cap.set(cv2.CAP_PROP_POS_MSEC,t*1000);ok,im=cap.read();assert ok;ims.append(im)
cap.release();im=np.median(np.array(ims),axis=0).astype(np.uint8);cv2.imwrite(c['output']+'/median.jpg',im)
a=cv2.warpPerspective(im,np.array(tr.aerial_homography),(tr.aerial_width,tr.aerial_height));hsv=cv2.cvtColor(a,cv2.COLOR_BGR2HSV);mask=cv2.inRange(hsv,np.array([15,90,90]),np.array([40,255,255]));cv2.imwrite(c['output']+'/median-aerial.jpg',a);cv2.imwrite(c['output']+'/yellow-mask.png',mask)
for lo,hi in zip(np.linspace(0,a.shape[0],11,dtype=int)[:-1],np.linspace(0,a.shape[0],11,dtype=int)[1:]):
 y,x=np.where(mask[lo:hi]>0);print(lo,hi,len(x),np.percentile(x,[5,50,95]).tolist() if len(x) else None)
