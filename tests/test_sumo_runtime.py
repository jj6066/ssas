from pathlib import Path
import os

import pytest

from sumo_runtime import sumo_environment


def test_native_package_supplies_schemas_without_shell_setting(monkeypatch):
    monkeypatch.delenv('SUMO_HOME', raising=False)
    monkeypatch.setenv('PATH', os.defpath)
    executable, environment = sumo_environment()
    assert Path(executable).is_file()
    assert (Path(environment['SUMO_HOME']) / 'data/xsd/routes_file.xsd').is_file()


def test_explicit_invalid_home_fails_instead_of_silent_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv('SUMO_HOME', str(tmp_path))
    with pytest.raises(RuntimeError, match='local schema is missing'):
        sumo_environment()


def test_missing_schema_dependency_is_detected_before_export(tmp_path, monkeypatch):
    monkeypatch.setenv('SUMO_HOME', str(tmp_path))
    schemas = tmp_path / 'data/xsd'
    schemas.mkdir(parents=True)
    for name in ('routes_file.xsd', 'net_file.xsd', 'sumoConfiguration.xsd'):
        (schemas / name).write_text('<schema xmlns="http://www.w3.org/2001/XMLSchema">'
                                  '<include schemaLocation="missing.xsd"/></schema>')
    with pytest.raises(RuntimeError, match='missing.xsd'):
        sumo_environment()
