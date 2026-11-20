"""Photo projection must retain each calibration's source pixels, never SAM3."""
import sqlite3
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import geocord
import drawroad


@pytest.mark.parametrize('entrypoint', ['geocord', 'drawroad'])
def test_each_source_uses_its_own_first_frame_and_mapping(tmp_path, monkeypatch, entrypoint):
    monkeypatch.setenv('SSAS_ROAD_RENDER_CONFIG', str(tmp_path / 'missing-model.json'))
    # No renderer dependency is permitted even if the worker enables SUMO.
    monkeypatch.setitem(__import__('sys').modules, 'road_semantic_renderer', None)
    outputs = []
    for index, offset in enumerate((1, 3)):
        directory = tmp_path / str(index)
        directory.mkdir()
        database = directory / 'mapping.db'
        with sqlite3.connect(database) as conn:
            conn.execute('CREATE TABLE aerialdata (x INTEGER,y INTEGER,image_x INTEGER,image_y INTEGER)')
            conn.executemany('INSERT INTO aerialdata VALUES (?,?,?,?)',
                             [(offset + 2, 4, 2, 4), (offset + 2, 4, 3, 4)])
        before = database.read_bytes()
        yy, xx = np.indices((12, 16))
        frame = np.stack((xx * 10, yy * 15, np.full_like(xx, 40 + 100 * index)), axis=-1).astype(np.uint8)
        video = directory / 'source.avi'
        writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'FFV1'), 2, (16, 12))
        assert writer.isOpened()
        writer.write(frame)
        writer.write(255 - frame)  # Must not select another frame or average the video.
        writer.release()
        transform = SimpleNamespace(aerial_width=20, aerial_height=12,
                                    aerial_homography=[[1, 0, offset], [0, 1, 0], [0, 0, 1]])
        output = directory / 'aerialmap.png'
        if entrypoint == 'geocord':
            result = geocord.draw_aerialmap(transform, database, video, output)
        else:
            monkeypatch.setattr(drawroad.RoadTransformation, 'from_database', lambda _: transform)
            result = drawroad.draw_road(database, video, output)
        expected = np.zeros((12, 20, 3), dtype=np.uint8)
        expected[:, offset:offset + 16] = frame
        expected[4, offset + 2] = np.rint((frame[4, 2].astype(float) + frame[4, 3]) / 2)
        actual = cv2.imread(str(output))
        assert np.array_equal(actual, expected)
        assert database.read_bytes() == before
        assert 'road_render' not in result
        outputs.append(actual)
    assert not np.array_equal(*outputs)


@pytest.mark.parametrize('module', [geocord, drawroad])
def test_photo_cli_rejects_semantic_override(module):
    with pytest.raises(SystemExit) as exc:
        parser = geocord._build_parser() if module is geocord else drawroad.build_parser()
        parser.parse_args(['--video', 'source.mp4',
                                         '--road-render-config', 'semantic.json'])
    assert exc.value.code == 2
