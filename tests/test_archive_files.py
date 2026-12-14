from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from ssas_api.archive_files import inventory, remove_files, UnsafeFile


@pytest.fixture
def media(tmp_path):
    trans = Path(uuid4().hex)
    case = uuid4().hex
    run = uuid4()
    locations = {'data': tmp_path / trans, 'hls': tmp_path / 'hls'}
    output = locations['data'] / case / 'projects' / 'runs' / str(run)
    output.mkdir(parents=True)
    stream = locations['hls'] / case / str(run) / 'tracking'
    stream.mkdir(parents=True)
    (stream / 'index.m3u8').write_bytes(b'playlist')
    (stream / 'clip.ts').write_bytes(b'segment')
    (output / 'run.bin').write_bytes(b'video')
    return ((locations, trans), case, [run]), output, stream


def test_keep_other_playlist_and_segments(media, tmp_path):
    args, output, stream = media
    playlist = str((stream / 'index.m3u8').relative_to(tmp_path))
    protected = ({playlist}, {str(stream.relative_to(tmp_path))})
    manifest = inventory(*args, [], [], protected)
    assert sum(size for _, size in manifest['files'].values()) == len(b'video')
    remove_files(args[0], manifest, protected)
    assert (stream / 'clip.ts').read_bytes() == b'segment'
    assert not output.exists()


def test_replay_after_unlink_before_commit(media):
    args, output, stream = media
    protected = (set(),set())
    manifest = inventory(*args, [], [], protected)
    remove_files(args[0], deepcopy(manifest), protected)
    remove_files(args[0], manifest, protected)
    assert not stream.exists() and not output.exists()


def test_unexpected_output_and_parent_swap(media, tmp_path):
    args, output, stream = media
    protected = (set(),set())
    manifest = inventory(*args, [], [], protected)
    moved = tmp_path / uuid4().hex
    output.rename(moved)
    output.symlink_to(moved)
    with pytest.raises(OSError):
        remove_files(args[0], manifest, protected)
    assert (moved / 'run.bin').read_bytes() == b'video'
    output.unlink()
    moved.rename(output)
    (output / 'unexpected').touch()
    with pytest.raises(OSError):
        remove_files(args[0], manifest, protected)
    assert (output / 'unexpected').is_file()


def test_outside_paths_and_root_change(media, tmp_path):
    args, output, stream = media
    config, case, runs = args
    protected = (set(),set())
    for path in (str(output / 'run.bin'), str(output.relative_to(tmp_path) / '..' / 'escape'),
                 str(config[1] / case / 'calibration' / 'map')):
        item = dict(storage_backend='local', storage_key=None, relative_path=path)
        with pytest.raises(UnsafeFile):
            inventory(*args, [], [item], protected)
    manifest = inventory(*args, [], [], protected)
    with pytest.raises(UnsafeFile):
        remove_files(({**config[0], 'data':tmp_path}, config[1]), manifest, protected)
    assert (output / 'run.bin').read_bytes() == b'video'
