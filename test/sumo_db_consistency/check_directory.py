"""Read-only PostgreSQL to existing SUMO directory audit; never executes the exporter."""
import argparse, ast, collections, datetime, hashlib, json, math, sys, zipfile
from pathlib import Path
import xml.etree.ElementTree as E
import psycopg
from psycopg.rows import dict_row
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tests'))
from api_test_runtime import running_api_environment
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--project',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
def constant(file,name):
 for n in ast.parse((ROOT/file).read_text()).body:
  if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in n.targets):return ast.literal_eval(n.value)
 raise ValueError(name)
types=constant('aerialdata/sumotrajectory.py','VEHICLE_TYPES')
lengths=constant('aerialdata/physical_kinematics.py','VEHICLE_LENGTH_M_BY_CLASS')
class DirectoryReader:
 def __enter__(self):return self
 def __exit__(self,*args):pass
 def read(self,name):
  path=(a.source/name).resolve()
  if not path.is_relative_to(a.source.resolve()):raise ValueError('Path outside source')
  return path.read_bytes()
 def namelist(self):return [str(p.relative_to(a.source)) for p in a.source.rglob('*') if p.is_file()]
with DirectoryReader() as z:
 m=json.loads(z.read('display-manifest.json'));source=json.loads(z.read('source-observations.json'))
 fcd=E.fromstring(z.read('observed.fcd.xml'));net=E.fromstring(z.read('net.xml'))
 routes=E.fromstring(z.read('routes.rou.xml'));flows=E.fromstring(z.read('flows.rou.xml'))
 exclusions=json.loads(z.read('fcd-exclusions.json'))
 checksums={n:hashlib.sha256(z.read(n)).hexdigest()==h for n,h in m['files'].items() if n in z.namelist()}
with psycopg.connect(running_api_environment()['SSAS_DATABASE_DSN'],row_factory=dict_row) as c:
 c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
 c.execute("SET LOCAL statement_timeout='30s'")
 projects=c.execute('SELECT id,name,current_run_id,calibration_id FROM core.project WHERE name=%s OR starts_with(name,%s)',(a.project,a.project+'-')).fetchall()
 matching_projects=[p for p in projects if str(p['id'])==m['project_id']]
 if len(matching_projects)!=1:raise ValueError('Manifest UUID must identify a project with requested name')
 project=matching_projects[0]
 if str(project['id'])!=m['project_id'] or str(project['current_run_id'])!=m['run_id']:
  raise ValueError('Directory does not match requested project current Run')
 if str(project['calibration_id'])!=m['calibration_id']:raise ValueError('Calibration mismatch')
 cal=c.execute('SELECT grid_meters,aerial_grid_height,aerial_grid_width FROM core.calibration_version WHERE id=%s',(m['calibration_id'],)).fetchone()
 counts=c.execute('SELECT flag<0 AS negative_flag,classid IS NULL AS null_class,count(*) FROM tracking.carlist WHERE run_id=%s GROUP BY 1,2',(m['run_id'],)).fetchall()
 db=c.execute('''SELECT flag,frameid,classid,physical_time_seconds,bottom_center_x_m,bottom_center_y_m,
 center_x_m,center_y_m,safety_heading_rad,speed_mps,acceleration_mps2 FROM tracking.carlist
 WHERE run_id=%s AND flag>=0 AND classid IS NOT NULL ORDER BY physical_time_seconds,flag''',(m['run_id'],)).fetchall()
 snapshot=c.execute('SELECT transaction_timestamp() AS time,current_setting(\'transaction_read_only\') AS read_only').fetchone()
def indexed(rows,key):
 out={};duplicates=[]
 for r in rows:
  k=key(r)
  if k in out:duplicates.append(k)
  out[k]=r
 return out,duplicates
key=lambda r:(r['flag'],r['frameid'])
di,dd=indexed(db,key);si,sd=indexed(source,key)
field_diff=collections.Counter();samples=[]
for k in di.keys()&si.keys():
 for field in di[k]:
  if di[k][field]!=si[k].get(field):
   field_diff[field]+=1
   if len(samples)<10:samples.append({'key':k,'field':field,'db':di[k][field],'export':si[k].get(field)})
fi,fd=indexed([dict(v.attrib,time=float(t.attrib['time'])) for t in fcd for v in t],lambda r:(int(r['id']),r['time']))
expected={};invalid=[]
for r in db:
 reasons=[k for k in ('physical_time_seconds','center_x_m','center_y_m','safety_heading_rad') if r[k] is None or not math.isfinite(r[k])]
 if reasons or r['classid'] not in types:invalid.append({'flag':r['flag'],'frameid':r['frameid'],'invalid':reasons});continue
 expected[(r['flag'],r['physical_time_seconds'])]=r
ox,oy=map(float,net.find('location').get('netOffset').split(','));height=(cal['aerial_grid_height']-1)*cal['grid_meters']
errors=collections.Counter();maxima=collections.defaultdict(float)
for k in expected.keys()&fi.keys():
 r=expected[k];v=fi[k];h=r['safety_heading_rad'];half=lengths[r['classid']]/2
 # Invert the documented SUMO front-bumper convention into the DB vehicle centre.
 x=float(v['x'])-ox-half*math.cos(h);y=height-(float(v['y'])-oy)-half*math.sin(h)
 maxima['center_position_error_m']=max(maxima['center_position_error_m'],math.hypot(x-r['center_x_m'],y-r['center_y_m']))
 angle=abs((float(v['angle'])-(90+math.degrees(h))+180)%360-180)
 maxima['heading_error_deg']=max(maxima['heading_error_deg'],angle)
 if v['type']!=types[r['classid']]:errors['type']+=1
 for col,attr in [('speed_mps','speed'),('acceleration_mps2','acceleration')]:
  if (r[col] is None)!=(attr not in v):errors[attr+'_null_mismatch']+=1
  elif r[col] is not None:
   delta=abs(r[col]-float(v[attr]));maxima[attr+'_error']=max(maxima[attr+'_error'],delta)
   if delta!=0:errors[attr+'_mismatch']+=1
first={}
for r in db:first.setdefault(r['flag'],r)
demand={}
for name,root,tag,idprefix,timeattr in [('routes',routes,'vehicle','','depart'),('flows',flows,'flow','flow_','begin')]:
 items,dups=indexed([dict(e.attrib) for e in root.findall(tag)],lambda v:int(v['id'].removeprefix(idprefix)))
 diff=collections.Counter();known_speed_diff=[];unknown=0
 for vid in first.keys()&items.keys():
  r=first[vid];v=items[vid]
  if float(v[timeattr])!=r['physical_time_seconds']:diff['entry_time']+=1
  if v['type']!=types[r['classid']]:diff['type']+=1
  if r['speed_mps'] is None:unknown+=1
  elif float(v['departSpeed'])!=r['speed_mps']:known_speed_diff.append({'vehicle_id':vid,'db_speed_mps':r['speed_mps'],'departSpeed':v['departSpeed']})
 demand[name]={'count':len(items),'duplicates':dups,'missing_ids':sorted(first.keys()-items.keys()),'extra_ids':sorted(items.keys()-first.keys()),'differences':dict(diff),'depart_speed_values':dict(collections.Counter(v['departSpeed'] for v in items.values())),'db_initial_speed_null':unknown,'known_initial_speed_mismatches':len(known_speed_diff),'examples':known_speed_diff[:5]}
report={'checked_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'input_directory':str(a.source.resolve()),'requested_project':a.project,'name_candidates':projects,'input_file_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(a.source.iterdir()) if p.is_file()},'run_id':m['run_id'],'project':project,'snapshot':snapshot,'database_row_groups':counts,'selected_db_rows':len(db),'source_rows':len(source),'unique_vehicles':len(first),'db_source':{'duplicate_db_keys':dd,'duplicate_source_keys':sd,'missing_keys':sorted(di.keys()-si.keys()),'extra_keys':sorted(si.keys()-di.keys()),'field_mismatches':dict(field_diff),'examples':samples},'calibration':cal,'manifest_calibration_matches':(cal['grid_meters'],cal['aerial_grid_height'],cal['aerial_grid_width'])==(m['grid_meters'],m['height'],m['width']),'manifest_checksums':checksums,'fcd':{'count':len(fi),'duplicates':fd,'missing_keys':sorted(expected.keys()-fi.keys()),'extra_keys':sorted(fi.keys()-expected.keys()),'invalid_db_poses':invalid,'export_exclusions':exclusions,'differences':dict(errors),'maximum_errors':dict(maxima),'missing_speed_in_db':sum(r['speed_mps'] is None for r in db),'missing_speed_in_fcd':sum('speed' not in v for v in fi.values()),'network_offset':[ox,oy]},'demand':demand,'limits':['Compares current stored observations to this directory; does not validate video detection accuracy or physical lane geometry.','Demand trajectories are autonomous simulation inputs, not measured replay.','Class lengths and type mapping are existing exporter assumptions, not measured vehicle dimensions.']}
a.output.mkdir(parents=True,exist_ok=True)
(a.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str)+'\n')
print(json.dumps(report,ensure_ascii=False,indent=2,default=str))
