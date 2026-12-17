"""Keep persisted coordinates fixed; register the surrounding background."""
from geocord import RoadTransformation
from pyproj import CRS,Transformer
from context_map import make as context_map

def make(cfg,rows,out):
 tr=RoadTransformation.from_control_points([(cfg['image'][k]['x'],cfg['image'][k]['y']) for k in ('lt','rt','rb','lb')],[(cfg['geo'][k]['latitude'],cfg['geo'][k]['longitude']) for k in ('lte','rte','rbe','lbe')])
 svg,roi,w,h,_,report=context_map(cfg,tr,out,background_to_calibration=True)
 crs=CRS.from_proj4(f"+proj=aeqd +lat_0={report['origin_lat']} +lon_0={report['origin_lon']} +datum=WGS84 +units=m")
 project=Transformer.from_crs(4326,crs,always_xy=True);d=report['display']
 def xy(latitude,longitude):
  east,north=project.transform(float(longitude),float(latitude))
  return [d['offset_x']+(east-d['x0'])*d['scale'],d['offset_y']+(d['y1']-north)*d['scale']]
 report['source']='persisted-observations.csv'
 return svg,roi,w,h,xy,report
