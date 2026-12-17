import json,zipfile,hashlib,sys,math,re
from pathlib import Path
import xml.etree.ElementTree as ET
from sumo_display_export import export_observations,export_demand,read_network,DEPART_SPEED_NOTE,digest,write_json
source,out=map(Path,sys.argv[1:])
with zipfile.ZipFile(source) as z:
 for name in z.namelist():
  assert Path(name).name==name
  (out/name).write_bytes(z.read(name))
 m=json.loads(z.read('display-manifest.json'))
 rows=json.loads(z.read('source-observations.json'))
 net=ET.parse(out/'net.xml')
 kw=dict(height_m=(m['height']-1)*m['grid_meters'],offset=tuple(map(float,net.find('location').get('netOffset').split(','))))
 export_observations(rows,out,**kw)
 export_demand(rows,read_network(out/'net.xml'),out,**kw)
 expected={}
 for r in sorted(rows,key=lambda r:r['physical_time_seconds']):
  v=r['speed_mps']
  if v is not None and math.isfinite(v) and v>=0:expected.setdefault(str(r['flag']),v)
 for name in z.namelist():
  data=(out/name).read_bytes()
  if name.endswith('.rou.xml'):
   assert re.sub(rb'departSpeed="[^"]+"',b'departSpeed="0"',data)==z.read(name),name
   actual={}
   for e in ET.fromstring(data):
    if e.tag not in ('flow','vehicle'):continue
    key=e.get('id').removeprefix('flow_')
    assert key not in actual
    actual[key]=float(e.get('departSpeed'))
    lane=e.get('route').removeprefix('route_')+'_'+e.get('departLane')
    assert actual[key]<=float(net.find(f".//lane[@id='{lane}']").get('speed'))
   assert actual==expected
   m['files'][name]=digest(out/name)
  else:assert data==z.read(name),name
 m['limitations'].append(DEPART_SPEED_NOTE)
 write_json(out/'display-manifest.json',m)
 with zipfile.ZipFile(out.parent/'sumo-export.zip','w',zipfile.ZIP_DEFLATED) as new:
  for n in z.namelist():new.write(out/n,n)
print(len(expected),min(expected.values()),max(expected.values()),digest(out/'observed.fcd.xml'))
