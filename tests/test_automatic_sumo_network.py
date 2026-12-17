import json
import math
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from automatic_sumo_network import generate_network, infer_lanes
from road_network_preview import Canvas
from sumo_display_export import automatic_network_source, build_export


def fixture_rows(direction='down'):
    return [dict(flag=1,frameid=i,classid=3,physical_time_seconds=i/10,
                 center_x_m=8.,center_y_m=3.+i, bottom_center_x_m=8.,bottom_center_y_m=3.+i,
                 safety_heading_rad=math.pi/2 if direction=='down' else -math.pi/2,
                 speed_mps=10.,acceleration_mps2=None) for i in range(4)]


def test_lane_count_comes_from_current_image_not_a_case_default():
    canvas=Canvas(160,240,.1,np.eye(3))
    road=np.zeros((240,160),bool)
    road[:,20:140]=True
    for stripes,expected in (((),1),((60,),2),((60,100),3)):
        paint=np.zeros_like(road)
        for x in stripes: paint[:,x:x+2]=True
        models,evidence=infer_lanes(road,paint,fixture_rows(),canvas)
        assert len(models['down'])==expected
        assert all(lane['width']>0 for lane in models['down'])
        assert len(evidence['down']['boundary_fractions'])==expected+1


def test_no_road_fails_without_borrowing_geometry():
    canvas=Canvas(160,240,.1,np.eye(3))
    mask=np.zeros((240,160),bool)
    with pytest.raises(ValueError,match='visible road'):
        infer_lanes(mask,mask,fixture_rows(),canvas)


def test_new_run_generates_net_and_hls_without_any_existing_network(tmp_path):
    source=np.zeros((240,160,3),np.uint8)
    source[:,20:140]=70
    source[:,60:62]=255
    source[:,100:102]=255
    video=tmp_path/'new-source.mp4'
    writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'mp4v'),10,(160,240))
    for _ in range(4): writer.write(source)
    writer.release()
    aerial=tmp_path/'aerial.png'
    cv2.imwrite(str(aerial),source)
    context=SimpleNamespace(run_id=uuid4(),project_id=uuid4(),calibration_id=uuid4(),
        source_video=video,aerialmap=aerial,grid_meters=.1,fps=10.,frame_count=4,case_root=tmp_path/'fixture-case',
        calibration_config={'lt':[0,0],'rt':[159,0],'rb':[159,239],'lb':[0,239]})
    config=tmp_path/'recognition.json'
    config.write_text(json.dumps({'model_path':str(tmp_path),'device':'cuda',
                                 'prompts':{role:[role] for role in ('road','markings','islands','occluders')}}))
    def segment(image,prompt):
        mask=np.zeros(image.shape[:2],bool)
        if prompt=='road': mask[:,20:140]=True
        if prompt=='markings': mask[:,60:62]=True; mask[:,100:102]=True
        return mask,[]
    rows=fixture_rows()
    def recognize(ctx,observations,destination,configuration):
        return generate_network(ctx,observations,destination,configuration,segment=segment)
    with patch('automatic_sumo_network.generate_network',side_effect=recognize):
        network=automatic_network_source(context,rows,tmp_path/'result'/'sumo',config)
    assert (network/'net.xml').is_file()
    # Cached network is Run-bound and may only be reused with unchanged calibration.
    assert automatic_network_source(context,rows,tmp_path/'result'/'sumo',None)==network
    for name in ('car.png', 'motorcycle.png'):
        cv2.imwrite(str(tmp_path/name), np.full((16,16,4), (0,200,240,255), np.uint8))
    result=build_export(context,rows,{},network,tmp_path/'result'/'sumo',tmp_path/'streams'/'sumo'/'index.m3u8')
    assert result['hls_verification']['nb_read_frames']=='4'
    context.run_id=uuid4()
    with pytest.raises(ValueError,match='another Run'):
        automatic_network_source(context,rows,tmp_path/'result'/'sumo',None)


def test_unqualified_poses_do_not_block_other_valid_direction_evidence():
    canvas=Canvas(160,240,.1,np.eye(3))
    road=np.zeros((240,160),bool)
    road[:,20:140]=True
    rows=fixture_rows()
    rows[0]['center_x_m']=None
    models,evidence=infer_lanes(road,np.zeros_like(road),rows,canvas)
    assert models['down']
    assert evidence['down']['observations_without_usable_pose']==1


def test_single_frame_heading_flip_does_not_invent_opposite_carriageway():
    canvas=Canvas(160,240,.1,np.eye(3))
    road=np.zeros((240,160),bool)
    road[:,20:140]=True
    rows=fixture_rows()
    rows[0]['safety_heading_rad']=-math.pi/2
    models,_=infer_lanes(road,np.zeros_like(road),rows,canvas)
    assert set(models)=={'down'}


def test_observed_support_uses_stored_vehicle_dimensions_without_moving_anchors():
    from automatic_sumo_network import observed_road_support
    canvas=Canvas(160,240,.1,np.eye(3))
    rows=fixture_rows()
    original=[dict(row) for row in rows]
    support=observed_road_support(rows,canvas)
    assert support[30,80]
    assert not support[30,70]
    assert rows==original


def test_opposite_road_ribbons_do_not_cross_after_occlusion_fit():
    from shapely.geometry import LineString
    canvas=Canvas(160,240,.1,np.eye(3))
    road=np.zeros((240,160),bool)
    for y in range(canvas.height):
        shift=y//10
        road[y,20+shift:65+shift]=True
        road[y,95-shift:140-shift]=True
    rows=fixture_rows()
    for row in rows: row['center_x_m']=4.
    other=fixture_rows('up')
    for row in other:
        row['flag']=2;row['center_x_m']=11.;row['center_y_m']=8.-row['frameid']
    models,_=infer_lanes(road,np.zeros_like(road),rows+other,canvas)
    for left in models['down']:
        for right in models['up']:
            a=LineString(left['shape']).buffer(left['width']/2,cap_style=2)
            b=LineString(right['shape']).buffer(right['width']/2,cap_style=2)
            assert a.intersection(b).area < canvas.grid_meters**2


def test_transverse_paint_is_not_a_longitudinal_lane_separator():
    canvas=Canvas(160,240,.1,np.eye(3))
    road=np.zeros((240,160),bool);road[:,20:140]=True
    paint=np.zeros_like(road);paint[:,80:82]=True;paint[40:44,30:70]=True
    models,_=infer_lanes(road,paint,fixture_rows(),canvas)
    assert len(models['down'])==2


def test_mixed_traffic_curb_paint_does_not_suppress_dashed_separator():
    canvas = Canvas(160, 240, .1, np.eye(3))
    road = np.zeros((240, 160), bool)
    road[:, 20:140] = True
    paint = np.zeros_like(road)
    paint[:, 31:33] = True
    for y in range(0, 240, 40):
        paint[y:y+20, 79:81] = True
    rows = fixture_rows() + [dict(row, flag=2, classid=2) for row in fixture_rows()]
    models, _ = infer_lanes(road, paint, rows, canvas)
    assert [lane['width'] for lane in models['down']] == pytest.approx([5.95, 5.95], abs=canvas.grid_meters)
