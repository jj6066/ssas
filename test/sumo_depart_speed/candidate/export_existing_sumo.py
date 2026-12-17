"""Independent SUMO export from stored poses and explicit video recognition evidence; no DB writes."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
import subprocess
import psycopg
from psycopg.rows import dict_row

def complete_network(context, rows, traffic, args):
    """Build an isolated straight road-section export from measured image evidence."""
    import shutil
    import tempfile
    import cv2
    import numpy as np
    from scipy.ndimage import gaussian_filter1d
    from scipy.signal import find_peaks
    from scipy.optimize import minimize
    from geocord import estimate_homography
    out = args.output.resolve()
    speeds = estimated_depart_speeds(rows)
    prior = json.loads((out / 'export-manifest.json').read_text())
    if str(context['current_run_id']) != prior['context']['current_run_id']:
        raise ValueError('Current Run changed since trajectory export')
    for name, digest in prior['files'].items():
        if hashlib.sha256((out / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f'Existing export changed: {name}')
    if (out / 'net.xml').exists():
        raise FileExistsError('Refusing to overwrite network export')
    evidence = json.loads(args.recognition_evidence.read_text())
    source = cv2.imread(str(args.source_image))
    road = cv2.imread(str(args.road_mask), cv2.IMREAD_GRAYSCALE)
    island = cv2.imread(str(args.island_mask), cv2.IMREAD_GRAYSCALE)
    if source is None or road is None or island is None or source.shape[:2] != road.shape or road.shape != island.shape:
        raise ValueError('Missing or mismatched recognition inputs')
    with psycopg.connect(running_api_environment()['SSAS_DATABASE_DSN'], row_factory=dict_row) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        cal = conn.execute('SELECT * FROM core.calibration_version WHERE id=%s', (context['calibration_id'],)).fetchone()
        videos = conn.execute('''SELECT COALESCE(ar.relative_path,ar.storage_key) AS path FROM core.video_asset v JOIN storage.artifact ar ON ar.id=v.artifact_id
            WHERE v.project_id=%s''', (context['project_id'],)).fetchall()
        data_root = conn.execute("SELECT config_value #>> '{}' AS path FROM public._systeminfo WHERE config_key='root_path'").fetchone()['path']
    if str(Path(evidence['source']['source_video']).resolve()) not in [str((Path(data_root)/v['path']).resolve()) for v in videos]:
        raise ValueError('Recognition evidence belongs to another source video')
    width, height, grid = int(context['aerial_grid_width']), int(context['aerial_grid_height']), float(context['grid_meters'])
    points = [(cal[k+'_image_x'], cal[k+'_image_y']) for k in ('lt','rt','rb','lb')]
    H = np.asarray(estimate_homography(points,[(0,0),(width-1,0),(width-1,height-1),(0,height-1)]))
    if not np.allclose(H, evidence['calibration']['homography']):
        raise ValueError('Recognition evidence calibration does not match Project')
    if not (0 < args.curb_quantile < .5 and 0 < args.minimum_support_ratio < 1 and args.line_cluster_pixels > 0):
        raise ValueError('Invalid recognition parameters')
    # Model only the calibrated longitudinal observation window; do not invent intersections.
    corners = np.array([[[0.,0.],[source.shape[1]-1.,0.],[source.shape[1]-1.,source.shape[0]-1.],[0.,source.shape[0]-1.]]])
    projected = cv2.perspectiveTransform(corners, H)[0]
    xmin, xmax = math.floor(projected[:,0].min()), math.ceil(projected[:,0].max())
    shift = np.array([[1.,0.,-xmin],[0.,1.,0.],[0.,0.,1.]])
    road_warp = cv2.warpPerspective(road,shift@H,(xmax-xmin+1,height),flags=cv2.INTER_NEAREST)>0
    island_warp = cv2.warpPerspective(island,shift@H,(xmax-xmin+1,height),flags=cv2.INTER_NEAREST)>0
    iy, ix = np.nonzero(island_warp)
    direction_x={name:float(np.median([r['center_x_m']/grid for r in rows
        if (math.sin(r['safety_heading_rad'])>=0)==down])) for name,down in (('down',True),('up',False))}
    if direction_x['down']>=direction_x['up']:raise ValueError('Unsupported carriageway orientation')
    between=(ix+xmin>direction_x['down'])&(ix+xmin<direction_x['up'])
    iy,ix=iy[between],ix[between]
    if not len(ix):
        raise ValueError('No divider evidence; this exporter requires a divided road section')
    divider = float(np.median(ix)+xmin)
    # Extract the largest observed road interval on each side of the divider per row.
    ylo, yhi = int(iy.min()), int(iy.max())
    profiles = []
    split = int(round(divider-xmin))
    for y in range(ylo,yhi+1):
        ends=[]
        for target,offset, values in ((direction_x['down'],0,road_warp[y,:split]),(direction_x['up'],split,road_warp[y,split:])):
            changes=np.diff(np.r_[False,values,False].astype(int))
            starts,stops=np.where(changes==1)[0],np.where(changes==-1)[0]
            if not len(starts): break
            distance=np.maximum(starts+offset+xmin-target,0)+np.maximum(target-(stops+offset+xmin),0)
            k=int(np.argmin(distance))
            ends.append((starts[k]+offset+xmin,stops[k]-1+offset+xmin))
        if len(ends)==2: profiles.append((y,ends[0][0],ends[1][1]))
    profile=np.asarray(profiles,float)
    if not len(profile): raise ValueError('No two-sided road support')
    left_limit=float(np.quantile(profile[:,1],args.curb_quantile))
    right_limit=float(np.median(profile[:,2]))
    # Image line measurements -> calibration pixels. Cluster parallel evidence, not lane counts.
    raw=cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(cv2.cvtColor(source,cv2.COLOR_BGR2GRAY))[0]
    if raw is None: raise ValueError('No image line measurements')
    raw=raw.reshape(-1,2,2)
    projected=cv2.perspectiveTransform(raw,H)
    delta=projected[:,1]-projected[:,0]
    span=abs(delta[:,1])
    valid=(span>math.sqrt(height))&(abs(delta[:,0])<span*math.tan(math.radians(args.line_angle_tolerance_degrees)))
    valid &= (projected[:,:,1].min(axis=1)>=0)&(projected[:,:,1].max(axis=1)<height)
    lines=projected[valid];delta=delta[valid];span=span[valid]
    xmid=lines[:,:,0].mean(axis=1)+(height/2-lines[:,:,1].mean(axis=1))*delta[:,0]/delta[:,1]
    valid=(xmid>=left_limit)&(xmid<=right_limit+args.line_cluster_pixels)
    lines,xmid,span=lines[valid],xmid[valid],span[valid]
    origin=math.floor(left_limit)
    hist=np.bincount(np.maximum(0,np.rint(xmid-origin).astype(int)),weights=span,
        minlength=math.ceil(right_limit-origin+4*args.line_cluster_pixels))
    sigma=args.line_cluster_pixels/2
    smooth=gaussian_filter1d(hist,sigma)
    peaks,_=find_peaks(smooth,distance=max(1,round(2*args.line_cluster_pixels)))
    fits=[]
    for peak in peaks:
        selected=abs(xmid-(peak+origin))<=args.line_cluster_pixels
        support=float(span[selected].sum())
        if support<height*args.minimum_support_ratio: continue
        points=lines[selected].reshape(-1,2)
        coef=np.polyfit(points[:,1],points[:,0],1,w=np.repeat(np.sqrt(span[selected]),2))
        residual=points[:,0]-np.polyval(coef,points[:,1])
        inliers=abs(residual-np.median(residual))<=args.line_cluster_pixels
        if inliers.sum()>=2:
            coef=np.polyfit(points[inliers,1],points[inliers,0],1,w=np.repeat(np.sqrt(span[selected]),2)[inliers])
            residual=points[inliers,0]-np.polyval(coef,points[inliers,1])
        fits.append({'coefficients':coef.tolist(),'mid_x':float(np.polyval(coef,height/2)),
            'support_pixels':support,'fit_rmse_pixels':float(np.sqrt(np.mean(residual**2))),
            'source':'projected_video_line_segments','segments':lines[selected].tolist()})
    fits.sort(key=lambda f:f['mid_x'])
    left=[f for f in fits if f['mid_x']<divider]
    right=[f for f in fits if f['mid_x']>divider]
    print(json.dumps({'recognition':{'divider':divider,'left_limit':left_limit,'right_limit':right_limit,
        'fits':[{k:f[k] for k in ('mid_x','support_pixels','fit_rmse_pixels')} for f in fits]}}),flush=True)
    if len(left)<1 or len(right)<2: raise ValueError('Insufficient measured boundaries; no lane-count fallback')
    # The image road silhouette gives the occluded outer curb; fit a lower quantile envelope.
    yn=profile[:,0]/height
    initial=np.polyfit(yn,profile[:,1],1)
    def loss(p):
        err=profile[:,1]-(p[0]*yn+p[1])
        return float(np.sum(np.maximum(args.curb_quantile*err,(args.curb_quantile-1)*err)))
    opt=minimize(loss,initial,method='Nelder-Mead')
    if not opt.success: raise ValueError('Outer curb fit failed')
    coef=[float(opt.x[0]/height),float(opt.x[1])]
    curb={'coefficients':coef,'mid_x':float(np.polyval(coef,height/2)),
        'source':'lower_quantile_of_observed_road_mask','quantile':args.curb_quantile,
        'limitation':'Partly tree-occluded curb; inferred envelope, not a surveyed boundary.'}
    left=[curb]+left
    # Divider-facing lines are the inner road edges; the rightmost line is the visible outer curb.
    boundaries={'down':left,'up':right}
    for direction,bounds in boundaries.items():
        painted=[b for b in bounds if b['source']=='projected_video_line_segments']
        slope=float(np.median([b['coefficients'][0] for b in painted]))
        for bound in bounds:
            bound['measured_coefficients']=bound['coefficients']
            bound['coefficients']=[slope,bound['mid_x']-slope*height/2]
        # Parallel regularization prevents gaps between adjacent constant-width SUMO lanes.
        # It is confined to the export; every unregularized measurement remains in evidence.
    native_height=(height-1)*grid
    lane_models={}
    for direction, bounds in boundaries.items():
        pairs=list(zip(bounds,bounds[1:]))
        if direction=='up': pairs.reverse() # SUMO lane 0 is rightmost in travel direction.
        lanes=[]
        for index,(lo,hi) in enumerate(pairs):
            lcoef=np.asarray(lo['coefficients']);rcoef=np.asarray(hi['coefficients'])
            centre=(lcoef+rcoef)/2
            separation=np.polyval(rcoef-lcoef,[0,height-1])
            if (separation<=0).any(): raise ValueError('Crossing lane boundaries')
            lane_width=float(np.mean(separation)*grid/math.sqrt(1+centre[0]**2))
            xy=[(float(np.polyval(centre,y)*grid),float(native_height-y*grid)) for y in (0,height-1)]
            if direction=='up':xy.reverse()
            lanes.append({'index':index,'width':lane_width,'shape':xy})
        lane_models[direction]=lanes
    staged=Path(tempfile.mkdtemp(prefix='ssas-sumo-export-'))
    print(json.dumps({'staging':str(staged),'lanes':lane_models,'boundary_positions':{k:[f['mid_x'] for f in v] for k,v in boundaries.items()}},ensure_ascii=False),flush=True)
    def xml(name,root):
        ET.indent(root);(staged/name).write_bytes(ET.tostring(root,encoding='utf-8',xml_declaration=True))
    nodes,edges=ET.Element('nodes'),ET.Element('edges')
    speed_cap=max(r['speed_mps'] for r in rows if valid_speed(r['speed_mps']))
    for direction,lanes in lane_models.items():
        edge_shape=np.mean([l['shape'] for l in lanes],axis=0)
        for suffix,point in zip(('from','to'),edge_shape):
            ET.SubElement(nodes,'node',id=f'{direction}_{suffix}',x=str(point[0]),y=str(point[1]),type='dead_end')
        edge=ET.SubElement(edges,'edge',id=direction,**{'from':direction+'_from','to':direction+'_to'},
            numLanes=str(len(lanes)),speed=str(speed_cap),spreadType='center',
            shape=' '.join(f'{x},{y}' for x,y in edge_shape))
        for lane in lanes:
            ET.SubElement(edge,'lane',index=str(lane['index']),width=str(lane['width']),
                shape=' '.join(f'{x},{y}' for x,y in lane['shape']))
    xml('nodes.nod.xml',nodes);xml('edges.edg.xml',edges)
    subprocess.run(['netconvert','--node-files',str(staged/'nodes.nod.xml'),'--edge-files',str(staged/'edges.edg.xml'),
        '--output-file',str(staged/'net.xml'),'--offset.disable-normalization','true','--no-turnarounds','true'],check=True)
    # Check the compiled network actually preserves every explicitly measured lane shape and width.
    net=ET.parse(staged/'net.xml').getroot()
    compiled={e.attrib['id']:e.findall('lane') for e in net.findall('edge') if e.attrib.get('function')!='internal'}
    for direction,models in lane_models.items():
        if len(compiled[direction])!=len(models):raise ValueError('Compiled lane count changed')
        for actual,model in zip(compiled[direction],models):
            actual_shape=np.array([[float(v) for v in p.split(',')[:2]] for p in actual.attrib['shape'].split()])
            start,end=np.asarray(model['shape']);d=end-start
            offset=actual_shape-start
            lateral=np.abs(d[0]*offset[:,1]-d[1]*offset[:,0])/np.linalg.norm(d)
            if (lateral>grid).any():raise ValueError('Compiled lane alignment changed')
            if abs(float(actual.attrib['width'])-model['width'])>grid:raise ValueError('Compiled lane width changed')
            model['shape']=actual_shape.tolist()
            model['width']=float(actual.attrib['width'])
    by_vehicle={}
    for row in rows:by_vehicle.setdefault(row['flag'],[]).append(row)
    routes=ET.Element('routes')
    flows=ET.Element('routes')
    # Reuse the existing physical lengths; simulation speed cap is observed max, not a legal speed limit.
    for root in (routes,flows):
        for class_id,type_name in VEHICLE_TYPES.items():
            ET.SubElement(root,'vType',id=type_name,vClass=type_name,length=str(VEHICLE_LENGTH_M_BY_CLASS[class_id]),maxSpeed=str(speed_cap))
        for direction in lane_models:ET.SubElement(root,'route',id='route_'+direction,edges=direction)
    mapped=ET.parse(out/'observed.fcd.xml').getroot()
    assignments={};departs=[]
    def projection(x,y,model):
        p=np.array([x,y]);a,b=np.asarray(model['shape']);d=b-a
        fraction=float(np.dot(p-a,d)/np.dot(d,d));pos=float(np.clip(fraction,0,1)*np.linalg.norm(d))
        distance=float(np.linalg.norm(p-(a+np.clip(fraction,0,1)*d)))
        return distance,pos
    for vehicle,samples in by_vehicle.items():
        direction='down' if float(np.median([math.sin(s['safety_heading_rad']) for s in samples]))>=0 else 'up'
        first=samples[0];x=first['center_x_m'];y=native_height-first['center_y_m']
        distances=[projection(x,y,l) for l in lane_models[direction]]
        index=min(range(len(distances)),key=lambda i:distances[i][0]);model=lane_models[direction][index]
        depart=first['physical_time_seconds']
        attrs=dict(id=str(vehicle),type=VEHICLE_TYPES[first['classid']],route='route_'+direction,depart=repr(depart),
            departLane=str(index),departPos=repr(distances[index][1]),departSpeed=repr(speeds[vehicle]))
        departs.append((depart,vehicle,attrs));assignments[vehicle]=direction
    for _,_,attrs in sorted(departs):ET.SubElement(routes,'vehicle',**attrs)
    times=sorted({r['physical_time_seconds'] for r in rows})
    observation_interval=float(np.median(np.diff(times)))
    # One flow per observed vehicle preserves first-observed demand without choosing arbitrary bins.
    for depart,vehicle,attrs in sorted(departs):
        ET.SubElement(flows,'flow',id='flow_'+str(vehicle),type=attrs['type'],route=attrs['route'],
            begin=repr(depart),end=repr(depart+observation_interval),number='1',departLane=attrs['departLane'],
            departPos=attrs['departPos'],departSpeed=attrs['departSpeed'])
    distances=[]
    for step in mapped:
        for vehicle in step:
            direction=assignments[int(vehicle.attrib['id'])]
            candidates=[projection(float(vehicle.attrib['x']),float(vehicle.attrib['y']),l) for l in lane_models[direction]]
            index=min(range(len(candidates)),key=lambda i:candidates[i][0]);distance,pos=candidates[index]
            vehicle.set('lane',f'{direction}_{index}');vehicle.set('pos',repr(pos))
            distances.append(distance)
    xml('routes.rou.xml',routes);xml('flows.rou.xml',flows);xml('observed-mapped.fcd.xml',mapped)
    for name in ('routes.rou.xml','flows.rou.xml'):
        subprocess.run(['xmllint','--noout','--schema',str(args.sumo_schema.parent/'routes_file.xsd'),str(staged/name)],check=True)
    for route_file,config_name in (('routes.rou.xml','simulation.sumocfg'),('flows.rou.xml','flows.sumocfg')):
        cfg=ET.Element('configuration');inputs=ET.SubElement(cfg,'input')
        ET.SubElement(inputs,'net-file',value='net.xml');ET.SubElement(inputs,'route-files',value=route_file)
        tm=ET.SubElement(cfg,'time');ET.SubElement(tm,'end',value=str(math.ceil(times[-1]+max(l['width'] for ls in lane_models.values() for l in ls))))
        xml(config_name,cfg)
        subprocess.run(['sumo','-c',str(staged/config_name),'--end','0','--xml-validation','always','--no-step-log','true'],check=True)
    geometry={'lane_models':lane_models,'boundaries':boundaries,'calibration':evidence['calibration'],
        'method':'Image line clustering plus quantile curb envelope; straight divided road-section model.',
        'parameters':{k:getattr(args,k) for k in ('line_cluster_pixels','minimum_support_ratio','line_angle_tolerance_degrees','curb_quantile')},
        'speed_cap_mps':speed_cap,'speed_cap_source':'maximum stored observed speed; not a posted legal speed limit',
        'scope':'Calibrated longitudinal section only. No invented intersection links, signal plans or turn destinations.',
        'outer_curb_uncertainty':curb['limitation']}
    (staged/'geometry-evidence.json').write_text(json.dumps(geometry,ensure_ascii=False,indent=2))
    # Diagnostic vector overlay, distinct from the native SUMO background delivered below.
    preview=cv2.warpPerspective(source,H,(max(width,math.ceil(right_limit+args.line_cluster_pixels)),height))
    for bounds in boundaries.values():
        for bound in bounds:
            poly=np.array([[np.polyval(bound['coefficients'],y),y] for y in (0,height-1)],dtype=np.int32)
            cv2.polylines(preview,[poly],False,(0,0,255),max(1,round(math.sqrt(width)/10)))
    cv2.imwrite(str(staged/'geometry-overlay.png'),preview)
    native_screenshot(staged,args,lane_models)
    for name in ('source-image.png','road-mask.png','island-mask.png','recognition-evidence.json'):
        path={'source-image.png':args.source_image,'road-mask.png':args.road_mask,'island-mask.png':args.island_mask,'recognition-evidence.json':args.recognition_evidence}[name]
        shutil.copy2(path,staged/name)
    shutil.copy2(__file__,staged/'export_existing_sumo.py')
    result={'status':'network_and_demand_exported','context':context,'vehicle_count':len(by_vehicle),'observation_count':len(rows),
        'lanes':{k:len(v) for k,v in lane_models.items()},'native_renderer':'SUMO GUI standard scheme, same net.xml',
        'maximum_distance_to_nearest_direction_lane_m':max(distances),
        'lane_distance_quantiles_m':np.quantile(distances,[.5,.9,.95,.99,1]).tolist(),
        'limitations':[DEPART_SPEED_NOTE,curb['limitation'],'Routes/flows describe first-observed arrivals, not detector crossing counts.',
            'SUMO simulation may delay insertions and move vehicles differently; observed-mapped.fcd.xml retains measured coordinates.',
            'No intersection connectivity or traffic signals inferred beyond the calibrated section.'],
        'verification':{'netconvert':True,'sumo_routes_load':True,'sumo_flows_load':True,'routes_xsd':True,
            'coordinate_and_time_unchanged':all(sa.attrib==sb.attrib and len(sa)==len(sb) and
                all(all(b.attrib[k]==value for k,value in a.attrib.items()) for a,b in zip(sa,sb))
                for sa,sb in zip(ET.parse(out/'observed.fcd.xml').getroot(),mapped))}}
    (staged/'network-export-manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=str))
    for file in staged.iterdir():
        if (out/file.name).exists():raise FileExistsError(f'Refusing to overwrite {file.name}')
    for file in staged.iterdir():shutil.copy2(file,out/file.name)
    print(json.dumps({'output':str(out),**result},ensure_ascii=False,default=str),flush=True)


def native_screenshot(staged,args,lane_models):
    import time
    sys.path.insert(0,str(args.sumo_tools))
    import traci
    screenshot=staged/'network.png'
    sizes=args.snapshot_size.split(',')
    if len(sizes)!=2 or any(int(s)<=0 for s in sizes):raise ValueError('Invalid snapshot size')
    w,h=map(int,sizes)
    log=open(staged/'native-render.log','w')
    try:
        traci.start(['sumo-gui','-n',str(staged/'net.xml'),'--start','--quit-on-end','--end','10',
            '--window-size',args.snapshot_size,'--no-step-log','true'],stdout=log)
        view=traci.gui.getIDList()[0]
        traci.gui.setSchema(view,'standard')
        coords=[p for ls in lane_models.values() for l in ls for p in l['shape']]
        margin=max(l['width'] for ls in lane_models.values() for l in ls)
        traci.gui.setBoundary(view,min(p[0] for p in coords)-margin,min(p[1] for p in coords)-margin,
            max(p[0] for p in coords)+margin,max(p[1] for p in coords)+margin)
        settings=ET.Element('viewsettings')
        ET.SubElement(settings,'scheme',name='standard')
        centre=traci.gui.getOffset(view)
        ET.SubElement(settings,'viewport',zoom=str(traci.gui.getZoom(view)),x=str(centre[0]),y=str(centre[1]))
        ET.ElementTree(settings).write(staged/'viewsettings.xml',encoding='utf-8',xml_declaration=True)
        traci.simulationStep()
        time.sleep(1)
        traci.gui.screenshot(view,str(screenshot))
        traci.simulationStep()
        for _ in range(50):
            if screenshot.exists() and screenshot.stat().st_size>0:break
            time.sleep(.1)
        if not screenshot.exists():raise RuntimeError('Native screenshot was not written')
        traci.close()
        from PIL import Image
        image=Image.open(screenshot).convert('RGB')
        corners=[image.getpixel(p) for p in ((0,0),(image.width-1,0),(0,image.height-1),(image.width-1,image.height-1))]
        if len(set(corners))!=1 or len(image.getcolors(image.width*image.height))<2:
            raise RuntimeError('Native screenshot appears clipped or blank')
    finally:
        log.close()
    if args.netedit_preview:
        import re
        from PIL import ImageGrab
        with open(staged/'netedit-preview.log','w') as log:
            process=subprocess.Popen(['netedit','-s',str(staged/'net.xml'),'-g',str(staged/'viewsettings.xml'),
                '--window-size',args.snapshot_size],stdout=log,stderr=subprocess.STDOUT)
            try:
                target=None
                for _ in range(50):
                    if process.poll() is not None:raise RuntimeError('NetEdit exited before screenshot')
                    windows=subprocess.check_output(['xwininfo','-root','-tree'],text=True)
                    matches=[line for line in windows.splitlines() if 'net.xml' in line and 'netedit' in line.lower()]
                    if matches:
                        target=re.search(r'0x[0-9a-fA-F]+',matches[0]).group();break
                    time.sleep(.1)
                if not target:raise RuntimeError('NetEdit window not found')
                time.sleep(1)
                info=subprocess.check_output(['xwininfo','-id',target],text=True)
                vals=[int(re.search(rf'{key}:\s*(-?\d+)',info).group(1)) for key in
                    ('Absolute upper-left X','Absolute upper-left Y','Width','Height')]
                x,y,width,height=vals
                ImageGrab.grab(bbox=(x,y,x+width,y+height),xdisplay='').save(staged/'netedit-preview.png')
            finally:
                process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait()


def verify_existing(args):
    out=args.output
    original=ET.parse(out/'observed.fcd.xml').getroot()
    mapped=ET.parse(out/'observed-mapped.fcd.xml').getroot()
    if len(original)!=len(mapped):raise ValueError('Timestep count changed')
    for old,new in zip(original,mapped):
        if old.attrib!=new.attrib or len(old)!=len(new):raise ValueError('Observation time/count changed')
        for a,b in zip(old,new):
            if any(b.attrib[k]!=v for k,v in a.attrib.items()):raise ValueError('Stored trajectory attributes changed')
    subprocess.run(['xmllint','--noout','--schema',str(args.sumo_schema),str(out/'observed-mapped.fcd.xml')],check=True)
    vehicles={v.attrib['id'] for step in original for v in step}
    demand=ET.parse(out/'routes.rou.xml').getroot().findall('vehicle')
    flows=ET.parse(out/'flows.rou.xml').getroot().findall('flow')
    if {v.attrib['id'] for v in demand}!=vehicles or sum(int(f.attrib['number']) for f in flows)!=len(vehicles):
        raise ValueError('Demand counts do not match stored vehicle IDs')
    import tempfile
    import shutil
    with tempfile.TemporaryDirectory(prefix='ssas-export-verification-') as work:
        full={}
        for cfg in ('simulation.sumocfg','flows.sumocfg'):
            summary=Path(work)/(cfg+'.xml')
            # No fixed cutoff: drain all vehicles, and inspect the final native simulator counters.
            subprocess.run(['sumo','-c',str(out/cfg),'--end','-1','--summary-output',str(summary),'--no-step-log','true'],check=True)
            last=ET.parse(summary).getroot().findall('step')[-1].attrib
            if int(last['inserted'])!=len(vehicles) or int(last['running']) or int(last['waiting']):
                raise ValueError('Not every exported vehicle completed the native load/run check')
            full[cfg]=last
    shutil.copy2(__file__,out/'export_existing_sumo.py')
    report=json.loads((out/'network-export-manifest.json').read_text())
    report['verification'].update(coordinate_and_time_unchanged=True,mapped_fcd_xsd=True,
        native_simulations=full,netedit_preview_exists=(out/'netedit-preview.png').is_file())
    report['status']='complete_with_estimated_road_geometry'
    report['files']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir()
        if p.is_file() and p.name not in ('network-export-manifest.json','export-manifest.json','README.txt','trajectory-export-manifest.json')}
    (out/'network-export-manifest.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    previous=out/'export-manifest.json'
    if not (out/'trajectory-export-manifest.json').exists():shutil.copy2(previous,out/'trajectory-export-manifest.json')
    main=json.loads(previous.read_text())
    main.update(status=report['status'],network_manifest='network-export-manifest.json',
        network='net.xml',background='network.png',netedit_preview='netedit-preview.png')
    main['limitations']=report['limitations']
    previous.write_text(json.dumps(main,ensure_ascii=False,indent=2))
    (out/'README.txt').write_text('''獨立 SUMO 匯出成果

net.xml：由影片標線及校正資料建立的雙向路段模型。
network.png：SUMO GUI 原生 standard 顯示的路網底圖。
netedit-preview.png：同一份 net.xml 實際載入 NetEdit 的畫面（含編輯控制點）。
geometry-overlay.png：擬合邊界與原影片投影的核對圖。
routes.rou.xml / simulation.sumocfg：逐車首次觀測時間與路段需求。
flows.rou.xml / flows.sumocfg：等量的 SUMO flow 表達；不能與 routes 同時載入，否則重複計數。
observed.fcd.xml / observed-mapped.fcd.xml：原始已存車輛姿態、物理時間；後者只增加車道參照。
existing-traffic.json：既有交通分析資料原樣匯出，不是新計算結果。
geometry-evidence.json：所有線段量測、擬合、規則化與推估範圍。
network-export-manifest.json：驗證、來源、限制與檔案 SHA-256。

在本目錄開啟：netedit -s net.xml -g viewsettings.xml
執行車流：sumo-gui -c simulation.sumocfg
注意：SUMO 模擬會重新安排車輛運動與插入時間，不等於原始軌跡重播。
路網只含校正的縱向路段；沒有推測畫面外路口、轉彎去向或號誌。
樹木遮擋的外側路緣採影像道路遮罩下包絡估計，車道平行規則化僅用於匯出。
車流以首次觀測車輛為需求，不能宣稱是偵測線通過流量。

程式：export_existing_sumo.py（唯一新增的獨立程式，沒有接入既有流程）。
參數 --source-tree / --project / --output / --sumo-schema 為必填。
基本模式匯出既有 FCD；--complete-network 加入辨識證據與量測參數建立路網。
--render-only 重製原生底圖；--netedit-preview 同時擷取 NetEdit 載入畫面。
--verify-existing 核對原始軌跡、需求數量、XSD 並實跑 SUMO 直到車輛全部離開。
來源影像、道路與分隔島遮罩及 recognition-evidence.json 都已保存在本目錄，
不依賴原 /tmp 辨識快取；來源影片與校正仍以 Project/資料庫核對。
''',encoding='utf-8')
    print(json.dumps({'verified_vehicles':len(vehicles),'verified_observations':sum(len(s) for s in original),
        'output':str(out),'status':report['status']},ensure_ascii=False))


p = argparse.ArgumentParser()
p.add_argument('--source-tree', type=Path, required=True)
p.add_argument('--project', required=True)
p.add_argument('--output', type=Path, required=True)
p.add_argument('--sumo-schema', type=Path, required=True)
p.add_argument('--complete-network', action='store_true')
p.add_argument('--recognition-evidence', type=Path)
p.add_argument('--source-image', type=Path)
p.add_argument('--road-mask', type=Path)
p.add_argument('--island-mask', type=Path)
p.add_argument('--line-angle-tolerance-degrees', type=float)
p.add_argument('--line-cluster-pixels', type=float)
p.add_argument('--minimum-support-ratio', type=float)
p.add_argument('--curb-quantile', type=float)
p.add_argument('--sumo-tools', type=Path)
p.add_argument('--snapshot-size')
p.add_argument('--render-only', action='store_true')
p.add_argument('--netedit-preview', action='store_true')
p.add_argument('--verify-existing', action='store_true')
a = p.parse_args()
sys.path[:0] = [str(a.source_tree / 'tests'), str(a.source_tree / 'aerialdata')]
from sumo_depart_speed import DEPART_SPEED_NOTE, estimated_depart_speeds, valid_speed
from api_test_runtime import running_api_environment
from physical_kinematics import VEHICLE_LENGTH_M_BY_CLASS
from sumotrajectory import VEHICLE_TYPES

if a.verify_existing:
    verify_existing(a)
    raise SystemExit(0)

if a.render_only:
    geometry=json.loads((a.output/'geometry-evidence.json').read_text())
    native_screenshot(a.output,a,geometry['lane_models'])
    import shutil
    shutil.copy2(__file__,a.output/'export_existing_sumo.py')
    raise SystemExit(0)

with psycopg.connect(running_api_environment()['SSAS_DATABASE_DSN'], row_factory=dict_row) as c:
    c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
    context = c.execute('''SELECT p.id AS project_id,p.name,p.current_run_id,s.name AS site_name,
        s.casename,cv.id AS calibration_id,cv.grid_meters,cv.aerial_grid_height,
        cv.aerial_grid_width FROM core.project p JOIN core.site s ON s.id=p.site_id
        JOIN core.calibration_version cv ON cv.id=p.calibration_id WHERE p.id=%s''', (a.project,)).fetchone()
    if not context or not context['current_run_id']:
        raise ValueError('Project has no current run')
    run = context['current_run_id']
    rows = c.execute('''SELECT flag,frameid,physical_time_seconds,classid,
        bottom_center_x_m,bottom_center_y_m,center_x_m,center_y_m,safety_heading_rad,
        speed_mps,acceleration_mps2,source_kind,direction FROM tracking.carlist
        WHERE run_id=%s AND flag>=0 ORDER BY physical_time_seconds,flag''', (run,)).fetchall()
    traffic = {}
    for table in ('traffic_analysis_run','vehicle_operation_summary','traffic_interval_summary','traffic_line_crossing'):
        from psycopg import sql
        if table in ('traffic_interval_summary','traffic_line_crossing'):
            query = sql.SQL('SELECT t.* FROM analysis.{} t JOIN analysis.traffic_analysis_run r ON r.id=t.traffic_analysis_run_id WHERE r.run_id=%s').format(sql.Identifier(table))
        else:
            query = sql.SQL('SELECT * FROM analysis.{} WHERE run_id=%s').format(sql.Identifier(table))
        traffic[table] = c.execute(query,(run,)).fetchall()
if not rows:
    raise ValueError('No observations')
if a.complete_network:
    complete_network(context, rows, traffic, a)
    raise SystemExit(0)
root = ET.Element('fcd-export')
last_time = None
missing_speed = 0
height = (context['aerial_grid_height'] - 1) * context['grid_meters']
max_error = 0.0
vehicle_ids = set()
for row in rows:
    t = row['physical_time_seconds']
    required = [t,row['center_x_m'],row['center_y_m'],row['safety_heading_rad']]
    if any(v is None or not math.isfinite(v) for v in required):
        raise ValueError('Incomplete physical time or canonical pose; no fallback allowed')
    if row['classid'] not in VEHICLE_TYPES:
        raise ValueError('Unsupported class; no passenger fallback allowed')
    if t != last_time:
        step = ET.SubElement(root,'timestep',time=repr(t))
        last_time = t
    heading = row['safety_heading_rad']
    half = VEHICLE_LENGTH_M_BY_CLASS[row['classid']] / 2
    # Existing canonical centre in image-ground Y-down -> SUMO front bumper Y-up.
    x = row['center_x_m'] + half * math.cos(heading)
    y = height - (row['center_y_m'] + half * math.sin(heading))
    attrs = dict(id=str(row['flag']),x=repr(x),y=repr(y),
        angle=repr((90 + math.degrees(heading)) % 360),type=VEHICLE_TYPES[row['classid']])
    if row['speed_mps'] is not None:
        attrs['speed'] = repr(row['speed_mps'])
    else:
        missing_speed += 1
    if row['acceleration_mps2'] is not None:
        attrs['acceleration'] = repr(row['acceleration_mps2'])
    ET.SubElement(step,'vehicle',**attrs)
    max_error = max(max_error,abs((float(attrs['x'])-half*math.cos(heading))-row['center_x_m']),
        abs((height-float(attrs['y'])-half*math.sin(heading))-row['center_y_m']))
    vehicle_ids.add(row['flag'])
ET.indent(root)
payload = ET.tostring(root,encoding='utf-8',xml_declaration=True)
subprocess.run(['xmllint','--noout','--schema',str(a.sumo_schema),'-'],input=payload,check=True)
if max_error > 1e-10:
    raise ValueError('Pose round trip failed')
out = a.output.resolve()
out.mkdir(parents=True,exist_ok=True)
names = ['observed.fcd.xml','source-observations.json','existing-traffic.json','export-manifest.json','export_existing.py']
if any((out / n).exists() for n in names):
    raise FileExistsError('Refusing to overwrite an existing export')
(out / names[0]).write_bytes(payload)
(out / names[1]).write_text(json.dumps(rows,ensure_ascii=False,default=str),encoding='utf-8')
(out / names[2]).write_text(json.dumps(traffic,ensure_ascii=False,default=str),encoding='utf-8')
(out / names[4]).write_bytes(Path(__file__).read_bytes())
manifest = dict(context=context,status='partial_network_geometry_missing',observations=len(rows),
    vehicles=len(vehicle_ids),timesteps=len(root),missing_speed_attributes=missing_speed,
    physical_time_range=[rows[0]['physical_time_seconds'],rows[-1]['physical_time_seconds']],
    coordinate_transform={'x':'center_x_m + length_m/2*cos(safety_heading_rad)',
        'y':'(aerial_grid_height-1)*grid_meters-center_y_m-length_m/2*sin(safety_heading_rad)',
        'angle':'(90+degrees(safety_heading_rad)) mod 360'},
    vehicle_lengths_m=VEHICLE_LENGTH_M_BY_CLASS,source_pose_round_trip_max_error_m=max_error,
    fcd_schema_valid=True,schema_path=str(a.sumo_schema),
    traffic_rows={k:len(v) for k,v in traffic.items()},
    limitations=['No net.xml: persisted lane geometry is absent.',
        'No routes/flows: cannot assign edges without a road network.',
        'Existing traffic JSON is source data, not SUMO flow XML.',
        'Absent stored speeds are omitted, never replaced with zero.',
        'No smoothing, interpolation, lane snapping, time rebaselining or database writes.'],
    files={name:hashlib.sha256((out/name).read_bytes()).hexdigest() for name in names if name != names[3]})
(out / names[3]).write_text(json.dumps(manifest,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print(json.dumps({'output':str(out),**{k:v for k,v in manifest.items() if k in ('status','observations','vehicles','missing_speed_attributes','traffic_rows','source_pose_round_trip_max_error_m')}},ensure_ascii=False))
