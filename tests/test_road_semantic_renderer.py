import cv2
import numpy as np
import pytest

from road_network_preview import Canvas
from road_semantic_renderer import project_mask, render_masks, read_config, refine_masks
from rendersumonetvideo import BACKGROUND_COLOR, ROAD_COLOR, LANE_MARKING_COLOR


def canvas():
    return Canvas.from_dict({'width': 80, 'height': 100, 'grid_meters': 0.2,
                             'homography': [[1,0,8],[0,1,0],[0,0,1]]})


def scene():
    masks={name:np.zeros((100,80),bool) for name in ('road','markings','islands','occluders')}
    masks['road'][5:95,5:65]=True
    masks['markings'][10:90,20:23]=True
    masks['markings'][10:90,40:43]=True
    masks['islands'][30:60,38:46]=True
    masks['occluders'][65:80,18:25]=True
    return masks


def test_warp_keeps_existing_calibration_coordinates():
    masks=scene()
    projected=project_mask(masks['markings'],canvas())
    assert projected[20,29]
    assert not projected[20,20]
    image=render_masks(masks,canvas())
    assert tuple(image[20,29])==LANE_MARKING_COLOR
    assert tuple(image[40,49])==BACKGROUND_COLOR  # raised island is excluded
    assert tuple(image[70,29])==ROAD_COLOR       # pole/car is not a lane marking
    assert tuple(image[20,75])==BACKGROUND_COLOR


def test_missing_semantics_fail_without_inventing_geometry():
    masks=scene()
    masks['road'][:]=False
    with pytest.raises(ValueError,match='No road detected'):
        render_masks(masks,canvas())
    masks=scene()
    masks['markings'][:]=False
    with pytest.raises(ValueError,match='No road markings'):
        render_masks(masks,canvas())


def test_mismatched_masks_are_rejected():
    masks=scene()
    masks['islands']=np.zeros((5,5),bool)
    with pytest.raises(ValueError,match='dimensions disagree'):
        render_masks(masks,canvas())


def test_refinement_uses_visible_paint_width_and_rejects_blank_semantic_candidates():
    masks = scene()
    masks['markings'][10:90,17:27] = True
    source = np.full((100,80,3),70,np.uint8)
    source[10:90,20:23] = 230
    refined = refine_masks(source,masks)
    assert refined['markings'][20,21]
    assert not refined['markings'][20,25]  # coarse prediction does not widen paint
    assert not refined['markings'][20,41]  # semantic candidate without observed paint
    rendered = render_masks(refined,canvas())
    assert tuple(rendered[70,29]) == ROAD_COLOR  # no invented paint under an occluder


def test_surface_interpolation_requires_explicit_selected_occluders():
    masks = scene()
    masks['road'][20:30,30:34] = False
    masks['occluders'][20:30,30:34] = True
    source = np.full((100,80,3),70,np.uint8)
    source[10:90,20:23] = 230
    unfilled = refine_masks(source,masks)
    assert not unfilled['road'][25,31]
    selected = np.zeros((100,80),bool)
    selected[20:30,30:34] = True
    filled = refine_masks(source,masks,surface_occluders=selected)
    assert filled['road'][25,31]
    assert not filled['markings'][25,31]


def test_config_does_not_supply_hidden_model_or_prompts(tmp_path):
    path=tmp_path/'config.json'
    path.write_text('{}')
    with pytest.raises(ValueError,match='model_path'):
        read_config(path)


def test_segmentation_sees_source_pixels_before_coordinate_projection(tmp_path):
    from road_semantic_renderer import render_video_road
    path=tmp_path/'source.avi'
    writer=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*'MJPG'),10.0,(80,100))
    assert writer.isOpened()
    for _ in range(3):
        frame=np.full((100,80,3),70,np.uint8)
        frame[:,20:23]=240
        writer.write(frame)
    writer.release()
    masks=scene()
    def segment(image,prompt):
        # Source stripe is at x=20, not at projected x=28.
        assert image[20,21].min()>200
        assert image[20,29].max()<100
        return masks[prompt], [1.0]
    image,evidence=render_video_road(path,canvas(),{
        'model_path':'fixture-only', 'device':'cuda', 'sample_count':3,
        'prompts':{role:[role] for role in masks},
    },segment=segment)
    assert tuple(image[20,29])==LANE_MARKING_COLOR
    assert evidence['source']['sample_frames']==[0,1,2]
    assert evidence['source']['sampling_plane']=='source'
    assert evidence['lane_count'] is None
    assert evidence['map_verification']=='not_performed'


def test_cli_does_not_publish_image_when_evidence_cannot_be_written(tmp_path, monkeypatch):
    import json
    import road_semantic_renderer as renderer
    calibration = tmp_path/'calibration.json'
    calibration.write_text(json.dumps(canvas().as_dict()))
    monkeypatch.setattr(renderer, 'read_config', lambda _: {})
    monkeypatch.setattr(renderer, 'render_video_road', lambda *args: (
        render_masks(scene(),canvas()), {'invalid_evidence':object()}))
    output = tmp_path/'road.png'
    with pytest.raises(SystemExit) as error:
        renderer.main(['--video',str(tmp_path/'source.avi'),
                       '--calibration-json',str(calibration),
                       '--config',str(tmp_path/'config.json'),'--output',str(output)])
    assert error.value.code == 2
    assert not output.exists()
    assert not output.with_suffix('.png.json').exists()
    assert not list(tmp_path.glob('.road-render-*'))
