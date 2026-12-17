"""Exercise the standalone CLI demand block without rebuilding its network or opening the DB."""
from pathlib import Path
import sys,json,math
import numpy as np
import xml.etree.ElementTree as ET
from sumo_depart_speed import estimated_depart_speeds,valid_speed
from sumotrajectory import VEHICLE_TYPES
from physical_kinematics import VEHICLE_LENGTH_M_BY_CLASS
import textwrap
out,old,new=map(Path,sys.argv[1:])
rows=json.loads((out/'source-observations.json').read_text())
m=json.loads((out/'display-manifest.json').read_text())
native_height=(m['height']-1)*m['grid_meters']
lane_models={edge.get('id'):[dict(shape=[list(map(float,p.split(','))) for p in lane.get('shape').split()]) for lane in edge.findall('lane')] for edge in ET.parse(out/'net.xml').findall('edge')}
def run(path):
    code=path.read_text()
    ns=globals().copy()
    for line in code.splitlines():
        if line.startswith(('    speeds = estimated_depart_speeds(', '    speed_cap=')):
            exec(line.strip(),ns)
    exec(textwrap.dedent(code[code.index('    by_vehicle={}'):code.index('    distances=[]\n    for step in mapped:')]),ns)
    return ns['routes'],ns['flows']
for before,after in zip(run(old),run(new)):
    count=0
    reference={e.get("id"):e.get("departSpeed") for file in ("routes.rou.xml","flows.rou.xml") for e in ET.parse(out/file).getroot()}
    for e in after:
        if 'departSpeed' in e.attrib:
            assert e.get("departSpeed")==reference[e.get("id")]
            e.set('departSpeed','0')
            count+=1
    assert ET.tostring(before)==ET.tostring(after)
    print('standalone demand unchanged except departSpeed',count)
