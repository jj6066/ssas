from unittest.mock import patch

import pytest

from drawroad import main


def test_explicit_database_and_video_do_not_need_or_select_a_default_case(tmp_path):
    database = tmp_path/"other.db"
    video = tmp_path/"other.mp4"
    result = {"aerial_width":100,"aerial_height":200,"mapping_rows":20,
              "output":str(tmp_path/"aerialmap.jpg")}
    with patch("drawroad.draw_road",return_value=result) as draw:
        assert main(["--database",str(database),"--video",str(video)]) == 0
    assert draw.call_args.args == (database,video,tmp_path/"aerialmap.jpg")


def test_explicit_root_and_case_resolve_the_requested_case(tmp_path):
    video = tmp_path/"second.mp4"
    result = {"aerial_width":100,"aerial_height":200,"mapping_rows":20,
              "output":str(tmp_path/"second"/"aerialmap.jpg")}
    with patch("drawroad.draw_road",return_value=result) as draw:
        assert main(["--root-path",str(tmp_path),"--case-name","second",
                     "--video",str(video)]) == 0
    assert draw.call_args.args == (tmp_path/"second"/"second.db",video,
                                   tmp_path/"second"/"aerialmap.jpg")


def test_missing_case_database_is_rejected_before_drawing(tmp_path):
    with patch("drawroad.draw_road") as draw:
        with pytest.raises(SystemExit) as error:
            main(["--video",str(tmp_path/"explicit.mp4")])
    assert error.value.code == 2
    draw.assert_not_called()
