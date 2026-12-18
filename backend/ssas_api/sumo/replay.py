"""Native observed-trajectory replay. Measurement output, never a safety verdict."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
import math
import sqlite3
import sys
import xml.etree.ElementTree as ET

from .common import encode, issue, require
from .replay_source import MODE, VERSION, engine_tools


def grid_tick(t, step, rounding):
    return int((Decimal(str(t))/Decimal(str(step))).to_integral_value(rounding=rounding))


def segments(rows, max_gap):
    result=[]
    for r in rows:
        if result:
            prev=result[-1][-1]
            require(r['physical_time_seconds']>prev['physical_time_seconds'] and r['frameid']>prev['frameid'],
                    'replay_source_invalid','同車觀測時間或幀號重複／倒序')
        if not result or r['frameid']!=result[-1][-1]['frameid']+1 or (
                r['physical_time_seconds']-result[-1][-1]['physical_time_seconds']>max_gap):
            result.append([])
        result[-1].append(r)
    return result


def interpolate(rows, times, t):
    i=bisect_left(times,t)
    if i<len(times) and times[i]==t:
        return rows[i]
    if i==0 or i==len(times):
        return None
    a,b=rows[i-1],rows[i]
    f=(t-times[i-1])/(times[i]-times[i-1])
    p=dict(a)
    for k in ('center_x_m','center_y_m','speed_mps'):
        p[k]=None if a[k] is None or b[k] is None else a[k]+f*(b[k]-a[k])
    p['safety_heading_rad']=a['safety_heading_rad']+f*math.remainder(
        b['safety_heading_rad']-a['safety_heading_rad'],math.tau)
    return p


class Stats:
    def __init__(self):
        self.n=0; self.total=0.; self.square=0.; self.maximum=None

    def add(self,v):
        self.n+=1;self.total+=v;self.square+=v*v
        self.maximum=v if self.maximum is None else max(self.maximum,v)

    def value(self):
        return dict(n=self.n,mean=self.total/self.n if self.n else None,
                    rmse=math.sqrt(self.square/self.n) if self.n else None,maximum=self.maximum)


def observed_points(grouped,types,vehicles,options):
    obs={};parts={}
    for vid,rows in grouped.items():
        parts[vid]=segments(rows,options['max_gap_s'])
        points=[]
        for n,part in enumerate(parts[vid]):
            for r in part:
                kind=types[vehicles[vid]['type_id']]
                points.append(dict(source='observed',vehicle_id=vid,sumo_vehicle_id=None,
                    time_s=r['physical_time_seconds'],frame_id=r['frameid'],
                    x_m=r['center_x_m'],y_m=r['center_y_m'],heading_rad=r['safety_heading_rad'],
                    speed_mps=r['speed_mps'],lane_id=None,type_id=kind['type_id'],
                    length_m=kind['length_m'],width_m=kind['width_m'],segment_id=f'observed:{vid}:{n}'))
        obs[vid]=points
    return obs,parts


def execute(path, job, run, data, executable, *, native_audit=False):
    """Called only by the existing resource-limited SUMO child process."""
    grouped,types,vehicles,geo=data
    options=job['parameters']['replay'];step=job['parameters']['step_length_s']
    snapshot=job['source']['replay_snapshot']
    dimensions=snapshot['dimensions']
    # Do not borrow implicit SUMO widths or re-estimate dimensions from tracking boxes.
    kinds={}
    for vid,rows in grouped.items():
        classes={r['classid'] for r in rows}
        require(len(classes)==1,'replay_source_invalid','同車分類不一致')
        dims=dimensions.get(str(rows[0]['classid']))
        require(dims is not None,'replay_dimensions_unavailable','缺少觀測車種尺寸')
        kind=vehicles[vid]['type_id']
        require(kind not in kinds or kinds[kind]==dims,'replay_dimensions_unavailable','車種尺寸對應不唯一')
        kinds[kind]=dims
        for r in rows:
            require(r['speed_mps'] is None or math.isfinite(r['speed_mps']) and r['speed_mps']>=0,
                    'replay_source_invalid','觀測速度無效')
    types={k:dict(v,**kinds[k],dimension_source='run_ttc_summary',dimension_source_revision=snapshot['revision'])
           for k,v in types.items() if k in kinds}
    obs,parts=observed_points(grouped,types,vehicles,options)
    starts=defaultdict(list);ends=defaultdict(list);records={};flat_parts={}
    for vid,groups in parts.items():
        for n,rows in enumerate(groups):
            first=grid_tick(rows[0]['physical_time_seconds'],step,ROUND_CEILING)
            last=grid_tick(rows[-1]['physical_time_seconds'],step,ROUND_FLOOR)
            key=(vid,n);flat_parts[key]=rows
            record=set()
            for r in rows:
                for rounding in (ROUND_FLOOR,ROUND_CEILING):
                    k=grid_tick(r['physical_time_seconds'],step,rounding)
                    if first<=k<=last:record.add(k)
            records[key]=record
            if first<=last:
                starts[first].append(key);ends[last+1].append(key)
    first_tick=min(starts) if starts else 0
    last_tick=max(ends) if ends else first_tick
    tree=ET.parse(path/'demand.xml')
    routes={r.get('id'):r.get('edges').split() for r in tree.findall('route')}
    route_by_vehicle={r.get('id'):r.get('route') for r in tree.findall('vehicle')}
    type_tree=ET.Element('routes')
    for v in tree.findall('vType'):
        if v.get('id') in types:
            kind=types[v.get('id')]
            ET.SubElement(type_tree,'vType',id=v.get('id'),vClass=v.get('vClass'),
                          length=str(kind['length_m']),width=str(kind['width_m']))
    ET.ElementTree(type_tree).write(path/'replay-types.xml',encoding='utf-8')
    sys.path.insert(0,str(engine_tools(executable)))
    import libsumo as engine
    cmd=[executable,'--net-file',str(path/'net.xml'),'--route-files',str(path/'replay-types.xml'),
         '--begin',str(first_tick*step),'--step-length',str(step),'--seed',str(job['parameters']['seed']),
         '--collision.action','none','--time-to-teleport','-1','--no-step-log','--xml-validation','never',
         '--precision',str(sys.float_info.dig),'--error-log',str(path/'warnings.log')]
    if native_audit:
        cmd+=['--fcd-output',str(path/'native-audit.fcd.xml')]
    engine.start(cmd)
    version=engine.getVersion()
    sim={v:[] for v in grouped};active={};entered=set()
    names=('position_m','heading_rad','length_m','width_m','speed_mps','time_s')
    errors={v:{k:Stats() for k in names} for v in grouped}
    count=0
    ox,oy=geo['offset']
    # FCD is explicitly a sparse native-getter readback, not a free model trajectory.
    with (path/'simulated.fcd.xml').open('wb') as fcd,(path/'summary.xml').open('wb') as progress:
        fcd.write(b'<?xml version="1.0"?><fcd-export source="libsumo-getters" recording="observation-bracketing-ticks">\n');progress.write(b'<summary>\n')
        try:
            for rid,edges in routes.items():engine.route.add(rid,edges)
            for tick in range(first_tick,last_tick+1):
                for vid,n in ends.get(tick,[]):
                    if vid in active:engine.vehicle.remove(vid);active.pop(vid)
                for vid,n in starts.get(tick,[]):
                    rows=flat_parts[(vid,n)]
                    active[vid]=(n,rows,[r['physical_time_seconds'] for r in rows])
                    engine.vehicle.add(vid,route_by_vehicle[vid],typeID=vehicles[vid]['type_id'],depart='now')
                    # Native protocol flags: keep exact XY; disable model-based overrides.
                    engine.vehicle.setSpeedMode(vid,96);engine.vehicle.setLaneChangeMode(vid,0)
                    entered.add(vid)
                t=tick*step;state_time=engine.simulation.getTime();expected={}
                for vid,(n,rows,times) in active.items():
                    p=interpolate(rows,times,state_time)
                    require(p is not None,'replay_time_invalid','引擎時間超出觀測區間')
                    expected[vid]=p;kind=types[vehicles[vid]['type_id']]
                    angle=p['safety_heading_rad'];half=kind['length_m']/2
                    engine.vehicle.setSpeed(vid,p['speed_mps'] if p['speed_mps'] is not None else -1)
                    engine.vehicle.moveToXY(vid,'',-1,p['center_x_m']+half*math.cos(angle)+ox,
                        geo['height']-p['center_y_m']-half*math.sin(angle)+oy,
                        angle=(90+math.degrees(angle))%360,keepRoute=2)
                engine.simulationStep()
                actual=set(engine.vehicle.getIDList())
                require(actual==set(expected),'replay_identity_mismatch','重播引擎漏車或新增車輛')
                xml_step=ET.Element('timestep',time=str(state_time))
                for vid in sorted(actual,key=int):
                    n=active[vid][0];p=expected[vid];kind=types[vehicles[vid]['type_id']]
                    x,y=engine.vehicle.getPosition(vid);heading=engine.vehicle.getAngle(vid)
                    angle=math.remainder(math.radians(heading-90),math.tau)
                    length,width=engine.vehicle.getLength(vid),engine.vehicle.getWidth(vid)
                    cx=x-ox-length/2*math.cos(angle);cy=geo['height']-y+oy-length/2*math.sin(angle)
                    speed=engine.vehicle.getSpeed(vid)
                    err=errors[vid]
                    err['position_m'].add(math.hypot(cx-p['center_x_m'],cy-p['center_y_m']))
                    err['heading_rad'].add(abs(math.remainder(angle-p['safety_heading_rad'],math.tau)))
                    err['length_m'].add(abs(length-kind['length_m']));err['width_m'].add(abs(width-kind['width_m']))
                    err['time_s'].add(abs(state_time-t))
                    if p['speed_mps'] is not None:err['speed_mps'].add(abs(speed-p['speed_mps']))
                    count+=1
                    if tick not in records[(vid,n)]:continue
                    lane=engine.vehicle.getLaneID(vid)
                    sim[vid].append(dict(source='simulated',vehicle_id=vid,sumo_vehicle_id=vid,
                        time_s=state_time,clock_after_step_s=engine.simulation.getTime(),frame_id=None,
                        x_m=cx,y_m=cy,heading_rad=angle,length_m=length,width_m=width,
                        speed_mps=speed if p['speed_mps'] is not None else None,
                        native_speed_mps=speed,source_speed_valid=p['speed_mps'] is not None,
                        lane_id=lane,type_id=kind['type_id'],segment_id=f'simulated:{vid}:{n}',
                        sample_kind='engine_tick_bracketing_observation'))
                    attrs=dict(id=vid,type=kind['type_id'],x=str(x),y=str(y),angle=str(heading),
                               length=str(length),width=str(width),lane=lane)
                    if p['speed_mps'] is not None:attrs['speed']=str(speed)
                    ET.SubElement(xml_step,'vehicle',**attrs)
                if len(xml_step):
                    fcd.write(ET.tostring(xml_step)+b'\n')
                    progress.write(ET.tostring(ET.Element('step',time=str(state_time),loaded=str(len(grouped)),
                        inserted=str(len(entered)),arrived=str(len(entered)-len(active)),running=str(len(active)),waiting='0'))+b'\n')
                    progress.flush()
            fcd.write(b'</fcd-export>');progress.write(b'</summary>')
        finally:
            engine.close()
    report=results(path,job,run,geo,types,vehicles,obs,sim,errors,parts)
    report['comparison']['engine']=dict(interface='libsumo.vehicle.moveToXY',version=version[1],
        protocol=version[0],recording='native_getter_observation_brackets',evaluated_vehicle_ticks=count)
    (path/'comparison.json').write_bytes(encode(report['comparison']))
    return report


def results(path,job,run,geo,types,vehicles,obs,sim,errors,parts):
    step=job['parameters']['step_length_s'];rows=[];unpaired_total=0
    conn=sqlite3.connect(path/'samples.sqlite')
    trips=ET.Element('tripinfos', source='observed-replay-intervals')
    try:
        conn.execute('CREATE TABLE point(t REAL,src TEXT,vid INTEGER,data BLOB,PRIMARY KEY(t,src,vid)) WITHOUT ROWID')
        for vid,points in obs.items():
            replay=sim[vid];times=[p['time_s'] for p in replay]
            position=Stats();heading=Stats();speed=Stats();unpaired=[]
            for a in points:
                t=a['time_s'];i=bisect_left(times,t);b=None
                if i<len(times) and times[i]==t:b=replay[i]
                elif i and i<len(times) and replay[i-1]['segment_id']==replay[i]['segment_id']:
                    left,right=replay[i-1],replay[i];f=(t-times[i-1])/(times[i]-times[i-1])
                    b={k:None if left[k] is None or right[k] is None else left[k]+f*(right[k]-left[k])
                       for k in ('x_m','y_m','speed_mps')}
                    b['heading_rad']=left['heading_rad']+f*math.remainder(right['heading_rad']-left['heading_rad'],math.tau)
                if b is None:
                    unpaired.append(dict(frame_id=a['frame_id'],time_s=t,reason='outside_engine_segment_coverage'))
                    continue
                position.add(math.hypot(a['x_m']-b['x_m'],a['y_m']-b['y_m']))
                heading.add(abs(math.remainder(a['heading_rad']-b['heading_rad'],math.tau)))
                if a['speed_mps'] is not None and b['speed_mps'] is not None:speed.add(abs(a['speed_mps']-b['speed_mps']))
            unpaired_total+=len(unpaired)
            conn.executemany('INSERT INTO point VALUES(?,?,?,?)',
                ((p['time_s'],p['source'],int(vid),encode(p)) for p in points+replay))
            first=replay[0]['time_s'] if replay else None;last=replay[-1]['time_s'] if replay else None
            rows.append(dict(vehicle_id=vid,sumo_vehicle_id=vid,type_id=vehicles[vid]['type_id'],mode=MODE,
                arrival_status='arrived' if replay else 'not_departed',completion_reason='observation_interval_ended',
                requested_depart_s=points[0]['time_s'],actual_depart_s=first,
                observed_first_s=points[0]['time_s'],observed_last_s=points[-1]['time_s'],
                simulated_first_s=first,simulated_last_s=last,
                entry_delay_s=first-points[0]['time_s'] if first is not None else None,
                exit_time_delta_s=last-points[-1]['time_s'] if last is not None else None,
                position_rmse_m=position.value()['rmse'],position_paired_sample_count=position.n,
                position_coverage=position.n/len(points),speed_mae_mps=speed.value()['mean'],
                speed_paired_sample_count=speed.n,observed_travel_time_s=None,
                simulated_travel_time_s=None,travel_time_delta_s=None,
                observed_sample_count=len(points),retained_engine_sample_count=len(replay),
                observed_segment_count=len(parts[vid]),null_observed_speed_count=sum(p['speed_mps'] is None for p in points),
                unpaired_samples=unpaired,same_time_position=position.value(),same_time_heading=heading.value(),
                commanded_errors={k:v.value() for k,v in errors[vid].items()},
                assessment='measurements_only',comparison_reasons=[issue('unapproved_tolerance','容差未核定')]))
            ET.SubElement(trips,'tripinfo',id=vid,depart=str(first if first is not None else -1),
                          arrival=str(last if last is not None else -1),vType=vehicles[vid]['type_id'],
                          completionReason='observation_interval_ended')
        conn.execute('CREATE INDEX by_vehicle ON point(vid,t,src)');conn.execute('CREATE INDEX by_source ON point(src,t)')
        conn.commit()
    finally:conn.close()
    ET.ElementTree(trips).write(path/'tripinfo.xml',encoding='utf-8')
    times=dict(kind='physical_time_seconds',observed_begin_s=min(v[0]['time_s'] for v in obs.values()),
        observed_end_s=max(v[-1]['time_s'] for v in obs.values()),
        simulated_begin_s=min((v[0]['time_s'] for v in sim.values() if v),default=None),
        simulated_end_s=max((v[-1]['time_s'] for v in sim.values() if v),default=None),
        origin_shift_s=0,playback_rate=1,engine_timestamp_semantics='step_start_fcd_time',
        recording='observation_brackets',gap_policy='separate_segments_no_extrapolation')
    warnings=list(job['warnings'])+[issue('metric_definition_unsupported','本模式未計算 TTC／PET；定義等價性未核定')]
    counts=dict(expected_vehicles=len(obs),observed_samples=sum(map(len,obs.values())),
        retained_engine_samples=sum(map(len,sim.values())),unpaired_observed_samples=unpaired_total,
        replayed_vehicles=sum(bool(v) for v in sim.values()),not_replayed_vehicles=sum(not v for v in sim.values()))
    scene=dict(simulation_id=job['simulation_id'],run_id=run['run_id'],mode=MODE,
        coordinate_system=dict(id='ssas_calibrated_m',x_axis='right',y_axis='down',position_anchor='vehicle_center',
            heading_unit='radian',heading_zero='positive_x',heading_positive='toward_positive_y',
            bounds=dict(min_x=0,min_y=0,max_x=geo['width'],max_y=geo['height']),
            grid_meters=run['calibration']['grid_meters'],calibration_id=run['calibration_id'],conversion_version='front_to_center_v1'),
        time_basis=times,network=geo['network'],observation_region=geo['region'],vehicle_types=list(types.values()),warnings=warnings)
    comparison=dict(simulation_id=job['simulation_id'],mode=MODE,assessment='measurements_only',
        policy=dict(version=VERSION,**job['parameters']['replay'],step_length_s=step,time_basis=times,
                    sample_scope='all_observations_including_outside_rectangle'),
        source=job['source']['replay_snapshot'],counts=counts,metrics={},warnings=warnings,
        safety_metrics=dict(TTC=dict(available=False,reason='metric_definition_unsupported'),
                            PET=dict(available=False,reason='metric_definition_unsupported')))
    return dict(rows=rows,step_length_s=step,scene=scene,comparison=comparison,
        simulated_samples=counts['retained_engine_samples'],progress=dict(simulation_time_s=times['observed_end_s'],
        simulation_end_s=times['observed_end_s'],loaded=len(obs),departed=counts['replayed_vehicles'],
        arrived=counts['replayed_vehicles'],running=0,waiting=0))
