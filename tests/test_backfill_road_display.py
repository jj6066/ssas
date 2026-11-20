from contextlib import nullcontext
from pathlib import Path

import cv2
import numpy as np
import pytest

from backfill_road_display import child, digest, publish_bundle, verify_video, verify_hls, updated_media_manifest


class Connection:
    def __init__(self, checksum, fail=False):
        self.checksum = checksum
        self.fail = fail
        self.writes = []

    def transaction(self):
        return nullcontext()

    def execute(self, statement, parameters):
        if statement.startswith('SELECT'):
            return self
        assert statement.startswith('UPDATE storage.artifact SET')
        self.writes.append((statement,parameters))
        if self.fail:
            raise RuntimeError('publication failed')

    def fetchone(self):
        return {'checksum_sha256':self.checksum}


@pytest.mark.parametrize('fail', [False, True])
def test_display_publication_preserves_url_and_restores_files_on_database_failure(tmp_path, fail):
    source=tmp_path/'new';source.mkdir();(source/'index.m3u8').write_text('new playlist')
    (source/'segment.ts').write_text('new segment')
    target=tmp_path/'live';target.mkdir();(target/'index.m3u8').write_text('old playlist')
    (target/'segment.ts').write_text('old segment')
    artifact={'id':'existing-id','checksum_sha256':digest(target/'index.m3u8'),
              '_path':target/'index.m3u8'}
    connection=Connection(artifact['checksum_sha256'],fail)
    if fail:
        with pytest.raises(RuntimeError,match='publication failed'):
            publish_bundle(connection,[(source,target)],[artifact],{'display_only':True},tmp_path/'backup')
    else:
        publish_bundle(connection,[(source,target)],[artifact],{'display_only':True},tmp_path/'backup')
    expected='old' if fail else 'new'
    assert (target/'index.m3u8').read_text()==expected+' playlist'
    assert (target/'segment.ts').read_text()==expected+' segment'
    assert connection.writes[0][1][-1]=='existing-id'
    assert (tmp_path/'backup/0/index.m3u8').read_text()=='old playlist'


def test_concurrent_artifact_change_is_rejected_before_replacing_file(tmp_path):
    source=tmp_path/'new.png';source.write_bytes(b'new')
    target=tmp_path/'live.png';target.write_bytes(b'old')
    artifact={'id':'existing','checksum_sha256':'expected','_path':target}
    with pytest.raises(RuntimeError,match='changed during'):
        publish_bundle(Connection('different'),[(source,target)],[artifact],{},tmp_path/'backup')
    assert target.read_bytes()==b'old'


def test_video_verification_rejects_timing_changes(tmp_path):
    video=tmp_path/'test.avi'
    writer=cv2.VideoWriter(str(video),cv2.VideoWriter_fourcc(*'MJPG'),12,(80,100))
    assert writer.isOpened()
    for _ in range(9):writer.write(np.zeros((100,80,3),np.uint8))
    writer.release()
    assert verify_video(video,80,100,12,9)['frames']==9
    with pytest.raises(ValueError,match='timing/canvas changed'):
        verify_video(video,80,100,24,9)


def test_paths_cannot_escape_configured_media_root(tmp_path):
    with pytest.raises(ValueError,match='escapes'):
        child(tmp_path,'../other/file.mp4')


def test_manifest_refresh_changes_only_media_metadata():
    original={'qa':{'status':'pending'},'record_sets':[{'value':42}],
              'artifacts':[{'artifact_id':'road','checksum':{'value':'old'},'size_bytes':1},
                           {'artifact_id':'analysis','checksum':{'value':'preserved'},'size_bytes':5}]}
    result,count=updated_media_manifest(original,{'road':{
        'checksum_sha256':'new','size_bytes':8,'metadata':{'display_only':True}}})
    assert count==1
    assert result['qa']==original['qa']
    assert result['record_sets']==original['record_sets']
    assert result['artifacts'][1]==original['artifacts'][1]
    assert result['artifacts'][0]['checksum']=={'algorithm':'sha256','value':'new'}
    assert original['artifacts'][0]['checksum']['value']=='old'


def test_hls_requires_complete_segments_and_matching_duration(tmp_path):
    playlist=tmp_path/'index.m3u8'
    (tmp_path/'segment.ts').write_bytes(b'fixture')
    playlist.write_text('#EXTM3U\n#EXTINF:0.750000,\nsegment.ts\n#EXT-X-ENDLIST\n')
    assert verify_hls(playlist,12,9)['duration_seconds']==0.75
    with pytest.raises(ValueError,match='duration changed'):
        verify_hls(playlist,12,18)
