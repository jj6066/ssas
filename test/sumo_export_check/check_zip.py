"""Read-only ZIP validation with native SUMO runs in a separate output directory."""
import argparse,hashlib,json,math,subprocess,zipfile
from pathlib import Path
from lxml import etree as E
p=argparse.ArgumentParser();p.add_argument('--zip',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--xsd-dir',type=Path,required=True);a=p.parse_args()
a.output.mkdir(parents=True,exist_ok=True);source=a.output/'extracted';source.mkdir(exist_ok=True)
r={'zip':str(a.zip),'zip_sha256':hashlib.sha256(a.zip.read_bytes()).hexdigest(),'schemas':{},'checksums':{},'simulations':{}}
with zipfile.ZipFile(a.zip) as z:
 r['crc_error']=z.testzip()
 for info in z.infolist():
  target=source/info.filename
  if not target.resolve().is_relative_to(source.resolve()) or info.external_attr>>16 & 0o170000==0o120000:raise ValueError('Unsafe archive entry')
  if info.is_dir():target.mkdir(parents=True,exist_ok=True);continue
  target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(z.read(info))
m=json.loads((source/'display-manifest.json').read_text());r['run_id']=m['run_id'];r['project_id']=m['project_id']
r['manifest_references_not_packaged']=[]
for name,digest in m['files'].items():
 path=source/name
 if not path.is_file():r['manifest_references_not_packaged'].append(name);continue
 r['checksums'][name]=hashlib.sha256(path.read_bytes()).hexdigest()==digest
schemas={'net.xml':'net_file.xsd','routes.rou.xml':'routes_file.xsd','flows.rou.xml':'routes_file.xsd','observed.fcd.xml':'fcd_file.xsd','simulation.sumocfg':'sumoConfiguration.xsd','flows.sumocfg':'sumoConfiguration.xsd','nodes.nod.xml':'nodes_file.xsd','edges.edg.xml':'edges_file.xsd'}
for name,schema in schemas.items():
 validator=E.XMLSchema(E.parse(str(a.xsd_dir/schema)));ok=validator.validate(E.parse(str(source/name)))
 r['schemas'][name]={'passed':ok,'errors':str(validator.error_log)}
for name in ['simulation.sumocfg','flows.sumocfg']:
 summary=a.output/(name+'.summary.xml');trip=a.output/(name+'.tripinfo.xml')
 command=['sumo','-c',str(source/name),'--xml-validation','always','--summary-output',str(summary),'--tripinfo-output',str(trip),'--no-step-log','true']
 try:
  done=subprocess.run(command,text=True,capture_output=True,timeout=120)
  (a.output/(name+'.log')).write_text(done.stdout+done.stderr)
  steps=E.parse(str(summary)).getroot() if summary.exists() else []
  r['simulations'][name]={'exit_code':done.returncode,'last_step':dict(steps[-1].attrib) if len(steps) else {},'stderr':done.stderr}
 except subprocess.TimeoutExpired:r['simulations'][name]={'timeout':True}
rows=json.loads((source/'source-observations.json').read_text());r['source_structure']=type(rows).__name__
if isinstance(rows,dict):r['source_keys']=list(rows)
root=E.parse(str(source/'observed.fcd.xml')).getroot();times=[float(t.get('time')) for t in root];vehicles=[v for t in root for v in t]
r['observations']={'count':len(vehicles),'unique_ids':len({v.get('id') for v in vehicles}),'timesteps':len(times),'time_range':[min(times),max(times)],'strict_time_order':all(b>a for a,b in zip(times,times[1:])),'missing_speed':sum(v.get('speed') is None for v in vehicles),'source_rows':len(rows),'manifest_count_matches':len(vehicles)==m['fcd_observations']}
assignments=json.loads((source/'demand-assignments.json').read_text());r['assignments']={'count':len(assignments),'opposed':sum(not x['direction_compatible'] for x in assignments),'maximum_distance_m':max(x['distance_m'] for x in assignments)}
r['strict_schema_passed']=all(v['passed'] for v in r['schemas'].values())
r['runtime_passed']=all(v.get('exit_code')==0 for v in r['simulations'].values())
(a.output/'report.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
print(json.dumps({k:v for k,v in r.items() if k!='manifest_references_not_packaged'},ensure_ascii=False,indent=2));print('Manifest-only media references',len(r['manifest_references_not_packaged']))
