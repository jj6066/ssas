"""Bind observed replay dimensions to this Run's registered safety snapshot."""
import json
import math
from pathlib import Path

from .common import Failure, digest, directory, encode, file_hash, require

MODE = 'observed_replay'
VERSION = 'observed-replay-measurements-v1'


def snapshot(db, run, config):
    root, base = directory(db, run)
    candidates = db.execute('''SELECT id,relative_path,checksum_sha256,size_bytes
        FROM storage.artifact WHERE run_id=%s AND project_id=%s AND site_id=%s
        AND available AND storage_backend='local' AND artifact_type='safety_analysis_result'
        AND relative_path LIKE '%%/ttc/summary.json' ''',
        (run['run_id'],run['project_id'],run['site_id'])).fetchall()
    require(len(candidates)==1, 'replay_dimensions_unavailable', '需要此 Run 唯一的 TTC 尺寸來源快照')
    a=candidates[0]
    path=root/a['relative_path']
    require(path.resolve()==path and path.is_relative_to(base) and path.is_file(),
            'replay_dimensions_unavailable','找不到此 Run 的尺寸來源')
    require(path.stat().st_size<=config['max_input_bytes'], 'input_limit','尺寸來源超出容量限制')
    checksum=file_hash(path)
    require(checksum==a['checksum_sha256'] and path.stat().st_size==a['size_bytes'],
            'source_changed','尺寸來源與登錄版本不符')
    try:
        summary=json.loads(path.read_bytes())
        params=summary['parameters']
        dims=params['vehicle_dimensions_by_class']
        require(params['trajectory_position_source']=='tracking.carlist.center_x_m/center_y_m'
                and params['trajectory_heading_source']=='tracking.carlist.safety_heading_rad',
                'replay_dimensions_unavailable','尺寸來源的車體參考點不相容')
        require(bool(dims), 'replay_dimensions_unavailable','缺少車體尺寸')
        for v in dims.values():
            for k in ('length_m','width_m'):
                require(type(v[k]) in (int,float) and math.isfinite(v[k]) and v[k]>0,
                        'replay_dimensions_unavailable','車體尺寸無效')
        payload=dict(artifact_id=str(a['id']),checksum_sha256=checksum,
                     dimensions=dims,ssas_metric_method=summary['method'],
                     position_reference_model=params.get('position_reference_model'),
                     time_basis_id=params.get('time_basis_id'),
                     physical_track_run_id=params.get('physical_track_run_id'),
                     physical_kinematics_run_id=params.get('physical_kinematics_run_id'))
    except (KeyError,TypeError,ValueError):
        raise Failure('replay_dimensions_unavailable','無法解析此 Run 的尺寸來源') from None
    return dict(payload, revision=digest(encode(payload)))


def engine_tools(executable):
    """Resolve the installed SUMO package, never import a separate pip engine."""
    import subprocess
    executable=str(Path(executable).resolve())
    owners=subprocess.check_output(['dpkg-query','-S',executable],text=True)
    packages={s.rsplit(': ',1)[0] for s in owners.splitlines() if s.endswith(': '+executable)}
    require(len(packages)==1,'replay_engine_unavailable','無法辨識系統 SUMO 套件')
    files=subprocess.check_output(['dpkg-query','-L',packages.pop()],text=True)
    schemas=[Path(s) for s in files.splitlines() if s.endswith('/data/xsd/routes_file.xsd')]
    require(len(schemas)==1,'replay_engine_unavailable','無法定位系統 SUMO')
    tools=schemas[0].parents[2]/'tools'
    require((tools/'libsumo/__init__.py').is_file(),'replay_engine_unavailable','缺少系統 libsumo')
    return tools
