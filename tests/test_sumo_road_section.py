import math
from pathlib import Path
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import uuid4

from sumo_road_section import (
    numeric_vehicle_id,
    road_following_metrics,
    write_replay_script,
    write_sumocfg,
    write_vtypes,
    load_source,
    build_parser,
)


def test_sumo_case_name_comes_from_run_site_instead_of_a_default():
    run_id = uuid4()
    context_row = (uuid4(),uuid4(),uuid4(),"road_section",8.0,32,0.05,
                   600,1400,"processing","another_section","succeeded")
    sample_row = (1,0,2,3.0,7.0,"detected",1.0)
    connection = MagicMock()
    connection.execute.side_effect = [SimpleNamespace(fetchone=lambda: context_row),
                                     SimpleNamespace(fetchone=lambda: ("/another/data",)),
                                     SimpleNamespace(fetchall=lambda: [sample_row])]
    database = MagicMock()
    database.__enter__.return_value = connection
    with patch("sumo_road_section.connect_postgres",return_value=database):
        context, samples = load_source("test",run_id,password=None)
    assert context.casename == "another_section"
    assert context.data_root == Path("/another/data")
    assert samples[0].vehicle_id == 1
    args = build_parser().parse_args(["--run-id",str(run_id),"--network","net.xml",
                                     "--gui-settings","gui.xml","--output-dir","out"])
    assert args.case_name is None


def test_road_following_metrics_match_sumo_ssm_formulas():
    relative, time_gap, ttc, drac, mdrac, flags = road_following_metrics(
        ego_speed=12.0,
        leader_speed=8.0,
        space_gap=20.0,
        perception_reaction_time=1.0,
    )
    assert relative == 4.0
    assert math.isclose(time_gap, 20.0 / 12.0)
    assert ttc == 5.0
    assert drac == 0.4
    assert mdrac == 0.5
    assert flags == ()


def test_road_following_metrics_leave_nonclosing_values_undefined():
    relative, time_gap, ttc, drac, mdrac, flags = road_following_metrics(
        ego_speed=5.0,
        leader_speed=7.0,
        space_gap=10.0,
        perception_reaction_time=1.0,
    )
    assert relative == -2.0
    assert time_gap == 2.0
    assert ttc is None
    assert drac is None
    assert mdrac is None
    assert flags == ()


def test_mdrac_is_undefined_at_or_below_reaction_time():
    relative, _, ttc, drac, mdrac, flags = road_following_metrics(
        ego_speed=12.0,
        leader_speed=2.0,
        space_gap=5.0,
        perception_reaction_time=1.0,
    )
    assert relative == 10.0
    assert ttc == 0.5
    assert drac == 10.0
    assert mdrac is None
    assert flags == ("mdrac_undefined_at_or_below_prt",)


def test_vehicle_id_normalization():
    assert numeric_vehicle_id("veh_42") == 42


def test_generated_replay_files_are_local_and_parseable(tmp_path: Path):
    write_vtypes(tmp_path / "case.vtypes.add.xml")
    write_sumocfg(
        tmp_path / "case.replay.sumocfg",
        case_name="case",
        last_time=10.0,
        step_length=0.25,
    )
    write_replay_script(tmp_path / "replay.sh", case_name="case")

    vtypes = ET.parse(tmp_path / "case.vtypes.add.xml").getroot()
    config = ET.parse(tmp_path / "case.replay.sumocfg").getroot()
    assert len(vtypes.findall("vType")) == 4
    assert config.find("./input/net-file").get("value") == "case.net.xml"
    assert (
        config.find("./fcd_replay_device/device.fcd-replay.file").get("value")
        == "case.fcd.xml"
    )
    script = (tmp_path / "replay.sh").read_text(encoding="utf-8")
    assert '"${run_dir}/case.replay.sumocfg"' in script
    assert (tmp_path / "replay.sh").stat().st_mode & 0o111
