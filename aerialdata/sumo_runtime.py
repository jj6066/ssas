"""Resolve native SUMO and its local schemas without shell-profile dependencies."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET


def xml_validator() -> str:
    configured = shutil.which('xmllint')
    # systemd starts the configured Python directly without activating Conda.
    candidate = Path(configured) if configured else Path(sys.executable).resolve().parent / 'xmllint'
    if not candidate.is_file() or not os.access(candidate, os.X_OK):
        raise RuntimeError('xmllint is required for complete offline SUMO XML validation')
    return str(candidate)


def sumo_environment() -> tuple[str, dict[str, str]]:
    executable = shutil.which('sumo')
    if executable is None:
        raise RuntimeError('Native SUMO executable is missing')
    xml_validator()
    executable = str(Path(executable).resolve())
    environment = os.environ.copy()
    configured = environment.get('SUMO_HOME', '').strip()
    if configured:
        home = Path(configured).expanduser().resolve()
    else:
        # Ask the installed executable's OS package for its data directory;
        # do not borrow a shell setting or assume a machine-specific prefix.
        try:
            owner = subprocess.check_output(
                ['dpkg-query', '-S', executable], text=True, stderr=subprocess.PIPE)
            packages = {line.rsplit(': ', 1)[0] for line in owner.splitlines()
                        if line.endswith(': ' + executable)}
            if len(packages) != 1:
                raise ValueError('SUMO executable has no unique package owner')
            files = subprocess.check_output(
                ['dpkg-query', '-L', packages.pop()], text=True, stderr=subprocess.PIPE)
            schemas = [Path(line) for line in files.splitlines()
                       if line.endswith('/data/xsd/routes_file.xsd')]
            if len(schemas) != 1:
                raise ValueError('SUMO package has no unique routes schema')
            home = schemas[0].parents[2]
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            raise RuntimeError('Cannot locate installed SUMO schemas; configure SUMO_HOME explicitly') from exc
    pending = [home / 'data' / 'xsd' / name for name in
               ('routes_file.xsd', 'net_file.xsd', 'sumoConfiguration.xsd')]
    visited = set()
    while pending:
        path = pending.pop().resolve()
        if path in visited:
            continue
        visited.add(path)
        if not path.is_file():
            raise RuntimeError(f'SUMO local schema is missing: {path}')
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError) as exc:
            raise RuntimeError(f'Cannot read SUMO local schema: {path}') from exc
        for child in root:
            if child.tag in ('{http://www.w3.org/2001/XMLSchema}include',
                             '{http://www.w3.org/2001/XMLSchema}import'):
                location = child.get('schemaLocation')
                if not location or '://' in location:
                    raise RuntimeError(f'SUMO schema dependency is not local: {path}')
                pending.append(path.parent / location)
    environment['SUMO_HOME'] = str(home)
    return executable, environment


def validate_export_xml(directory: Path, environment: dict[str, str]) -> None:
    """Validate complete files offline; SUMO's route loader may read incrementally."""
    validator = xml_validator()
    schemas = Path(environment['SUMO_HOME']) / 'data/xsd'
    for name, schema in (
        ('net.xml', 'net_file.xsd'),
        ('routes.rou.xml', 'routes_file.xsd'),
        ('flows.rou.xml', 'routes_file.xsd'),
    ):
        completed = subprocess.run(
            [validator, '--nonet', '--noout', '--schema', str(schemas / schema), str(directory / name)],
            capture_output=True, text=True, env=environment)
        if completed.returncode:
            raise ValueError(f'SUMO XML rejected {name}: {completed.stderr.strip()}')
