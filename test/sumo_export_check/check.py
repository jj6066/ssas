"""Validate an existing export without modifying its source or production data."""
import argparse,hashlib,json,math,shutil,subprocess
from pathlib import Path
from lxml import etree as E
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--xsd-dir',type=Path,required=True);a=p.parse_args()
a.output.mkdir(parents=True,exist_ok=True)
r={'source':str(a.source),'schemas':{},'checksums':{},'simulations':{}}
for manifest in a.source.glob('*manifest.json'):
 d=json.loads(manifest.read_text())
 for name,digest in d.get('files',{}).items():
  path=a.source/name
  r['checksums'][manifest.name+'/'+name]=path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==digest
for name,schema in [('net.xml','net_file.xsd'),('routes.rou.xml','routes_file.xsd'),('flows.rou.xml','routes_file.xsd'),('observed.fcd.xml','fcd_file.xsd'),('observed-mapped.fcd.xml','fcd_file.xsd'),('simulation.sumocfg','sumoConfiguration.xsd'),('flows.sumocfg','sumoConfiguration.xsd')]:
 validator=E.XMLSchema(E.parse(str(a.xsd_dir/schema)));ok=validator.validate(E.parse(str(a.source/name)))
 r['schemas'][name]={'passed':ok,'errors':str(validator.error_log)}
 shutil.copy2(a.source/name,a.output/name)
for name in ['simulation.sumocfg','flows.sumocfg']:
 summary=a.output/(name+'.summary.xml');trip=a.output/(name+'.tripinfo.xml')
 command=['sumo','-c',str(a.output/name),'--xml-validation','always','--summary-output',str(summary),'--tripinfo-output',str(trip),'--no-step-log','true']
 done=subprocess.run(command,text=True,capture_output=True,timeout=120)
 (a.output/(name+'.log')).write_text(done.stdout+done.stderr)
 steps=E.parse(str(summary)).getroot() if summary.exists() else []
 r['simulations'][name]={'exit_code':done.returncode,'last_step':dict(steps[-1].attrib) if len(steps) else {},'stderr':done.stderr}
manifest=json.loads((a.source/'export-manifest.json').read_text());rows=json.loads((a.source/'source-observations.json').read_text())
root=E.parse(str(a.source/'observed.fcd.xml')).getroot();times=[float(e.get('time')) for e in root];vehicles=[v for t in root for v in t]
r['observations']={'count':len(vehicles),'unique_ids':len({v.get('id') for v in vehicles}),'timesteps':len(times),'time_range':[min(times),max(times)],'strict_time_order':all(b>a for a,b in zip(times,times[1:])),'missing_speed':sum(v.get('speed') is None for v in vehicles),'source_rows':len(rows)}
lookup={(str(row['flag']),row['physical_time_seconds']):row for row in rows};error=0.;missing=0
for t in root:
 for v in t:
  row=lookup.get((v.get('id'),float(t.get('time'))))
  if row is None:missing+=1;continue
  length=manifest['vehicle_lengths_m'][str(row['classid'])];heading=row['safety_heading_rad']
  x=row['center_x_m']+length/2*math.cos(heading)
  y=(manifest['context']['aerial_grid_height']-1)*manifest['context']['grid_meters']-row['center_y_m']-length/2*math.sin(heading)
  error=max(error,math.hypot(x-float(v.get('x')),y-float(v.get('y'))))
r['source_match']={'unmatched':missing,'maximum_coordinate_error_m':error}
r['passed']=all(r['checksums'].values()) and all(v['passed'] for v in r['schemas'].values()) and all(v['exit_code']==0 for v in r['simulations'].values()) and missing==0 and error<1e-6
(a.output/'report.json').write_text(json.dumps(r,ensure_ascii=False,indent=2));print(json.dumps(r,ensure_ascii=False,indent=2))
