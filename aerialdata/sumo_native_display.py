"""Native SUMO standard-scheme background and existing emoji/ID presentation."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time
import socket

import cv2
import numpy as np

from aerial_replay import ground_to_pixel, overlay_scale, track_color, OVERLAY_REFERENCE_MIN_DIMENSION
from rendersumonetvideo import VehicleIconAtlas, draw_vehicle_labels
from video_overlay import DEFAULT_FONT, alpha_blend_bgra
from sumotrajectory import VEHICLE_TYPES
from replaytrajectory import TYPE_PROPERTIES
from sumo_runtime import sumo_environment


def native_runtime():
    _, environment = sumo_environment()
    commands = {name: shutil.which(name) for name in ('sumo-gui', 'Xvfb')}
    if not all(commands.values()):
        raise RuntimeError('Native SUMO rendering requires sumo-gui and Xvfb')
    tools = Path(environment['SUMO_HOME']) / 'tools'
    if not (tools / 'traci' / '__init__.py').is_file():
        raise RuntimeError('Installed SUMO TraCI tools are missing')
    if not DEFAULT_FONT.is_file():
        raise RuntimeError('Existing ID badge font is missing')
    return commands, environment, tools


def native_network_canvas(network: Path, *, width: int, height: int, grid_meters: float,
                          offset: tuple[float, float], evidence_path: Path | None = None):
    """Capture actual SUMO pixels, then map its reported viewport to Calibration pixels."""
    commands, environment, tools = native_runtime()
    # Keep native GUI controls from consuming tiny fixture/calibration canvases.
    # This affects capture resolution only; measured viewport mapping is explicit.
    window_width = max(width, OVERLAY_REFERENCE_MIN_DIMENSION)
    window_height = max(height, OVERLAY_REFERENCE_MIN_DIMENSION)
    sys.path.insert(0, str(tools))
    import traci
    with tempfile.TemporaryDirectory(prefix='ssas-native-sumo-') as directory:
        root = Path(directory)
        with (root / 'render.log').open('w+') as log:
            read_fd, write_fd = os.pipe()
            # A private screen, sized from the canvas, never a user's desktop.
            server = subprocess.Popen([commands['Xvfb'], '-displayfd', str(write_fd),
                '-screen', '0', f'{window_width * 2}x{window_height * 2}x24', '-nolisten', 'tcp'],
                pass_fds=(write_fd,), stdout=log, stderr=log)
            os.close(write_fd)
            connection = None
            gui_process = None
            try:
                if not select.select([read_fd], [], [], 20)[0]:
                    raise RuntimeError('Virtual display did not start')
                display = os.read(read_fd, 64).decode().strip()
                if not display.isdigit():
                    raise RuntimeError('Virtual display returned no display number')
                environment['DISPLAY'] = ':' + display
                with socket.socket() as reservation:
                    reservation.bind(('127.0.0.1', 0))
                    port = reservation.getsockname()[1]
                gui_process = subprocess.Popen([commands['sumo-gui'], '-n', str(network.resolve()),
                    '--start', '--quit-on-end', '--end', '10', '--window-size', f'{window_width},{window_height}',
                    '--no-step-log', 'true', '--registry-viewport', 'false',
                    '--remote-port', str(port)], env=environment, stdout=log, stderr=log)
                connection = traci.connect(port=port, numRetries=3, host='127.0.0.1', proc=gui_process)
                connection._socket.settimeout(20)
                view = connection.gui.getIDList()[0]
                connection.gui.setSchema(view, 'standard')
                connection.gui.setAngle(view, 0)
                ox, oy = offset
                connection.gui.setBoundary(view, ox - grid_meters / 2, oy - grid_meters / 2,
                    ox + (width - .5) * grid_meters, oy + (height - .5) * grid_meters)
                connection.simulationStep()
                boundary = connection.gui.getBoundary(view)
                screenshot = root / 'native.png'
                connection.gui.screenshot(view, str(screenshot))
                connection.simulationStep()
                deadline = time.monotonic() + 20
                source = None
                while time.monotonic() < deadline:
                    if screenshot.is_file():
                        source = cv2.imread(str(screenshot))
                        if source is not None:
                            break
                    time.sleep(.1)
                if source is None:
                    raise RuntimeError('Native SUMO screenshot was not produced')
                (xmin, ymin), (xmax, ymax) = boundary
                sh, sw = source.shape[:2]
                sx, sy = sw / (xmax - xmin), sh / (ymax - ymin)
                matrix = np.array([[grid_meters * sx, 0, (ox - xmin) * sx - .5],
                    [0, grid_meters * sy, (ymax - (oy + (height - 1) * grid_meters)) * sy - .5]])
                image = cv2.warpAffine(source, matrix, (width, height),
                    flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                    borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
                if np.ptp(image) == 0:
                    raise RuntimeError('Native SUMO screenshot is blank')
                if evidence_path is not None:
                    evidence_path.write_text(json.dumps({
                        'renderer': 'native SUMO GUI', 'scheme': 'standard',
                        'viewport_boundary_m': boundary, 'native_size': [sw, sh],
                        'calibrated_size': [width, height], 'grid_meters': grid_meters,
                        'net_offset_m': offset, 'target_to_native_pixels': matrix.tolist(),
                        'resampling': 'linear; no road geometry redrawn',
                    }, indent=2) + '\n')
                return image
            except Exception as exc:
                log.flush()
                log.seek(0)
                raise RuntimeError(f'Native SUMO rendering failed: {exc}; {log.read()[-4000:]}') from exc
            finally:
                if connection is not None:
                    try:
                        connection.close(wait=False)
                    except Exception:
                        pass
                if gui_process is not None and gui_process.poll() is None:
                    gui_process.terminate()
                    try:
                        gui_process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        gui_process.kill()
                        gui_process.wait()
                os.close(read_fd)
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def render_emoji_replay(background_path: Path, output: Path, rows, *, grid_meters: float,
                        fps: float, frame_count: int, car_icon: Path, motorcycle_icon: Path):
    """Same measured anchors and original frame timing; emoji instead of coloured dots."""
    background = cv2.imread(str(background_path))
    if background is None:
        raise ValueError('Cannot read native SUMO background')
    height, width = background.shape[:2]
    atlas = VehicleIconAtlas.load(car_icon, motorcycle_icon)
    if fps <= 0 or frame_count < 1:
        raise ValueError('SUMO replay requires valid source timing')
    scale = overlay_scale(width, height)
    by_frame = {}
    for row in rows:
        if row['bottom_center_x_m'] is None or row['bottom_center_y_m'] is None:
            continue
        by_frame.setdefault(row['frameid'], []).append(row)
    writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*'mp4v'), fps, (width, height))
    if not writer.isOpened():
        raise RuntimeError('Cannot create SUMO emoji replay')
    active = {}
    try:
        for frameid in range(frame_count):
            current = {}
            for row in by_frame.get(frameid, []):
                point = ground_to_pixel(row['bottom_center_x_m'], row['bottom_center_y_m'],
                                        grid_meters, width, height)
                if point is not None:
                    current[row['flag']] = (row, point)
            active = {vehicle: trail for vehicle, trail in active.items() if vehicle in current}
            frame = background.copy()
            for vehicle, (row, point) in current.items():
                active.setdefault(vehicle, []).append(point)
                if len(active[vehicle]) > 1:
                    cv2.polylines(frame, [np.array(active[vehicle], np.int32)], False,
                                  track_color(vehicle), max(2, round(3 * scale)), cv2.LINE_AA)
            labels = []
            for vehicle, (row, point) in current.items():
                kind = VEHICLE_TYPES[row['classid']]
                heading = row['safety_heading_rad']
                # Missing physical yaw is displayed as an unrotated symbol, never invented.
                angle = (90 + math.degrees(heading)) % 360 if heading is not None and math.isfinite(heading) else 0
                vehicle_width = TYPE_PROPERTIES[kind][2]
                icon = atlas.icon(kind, lane_width_m=vehicle_width,
                    lane_width_pixels=vehicle_width / grid_meters, angle=angle)
                ih, iw = icon.shape[:2]
                alpha_blend_bgra(frame, icon, left=point[0] - iw // 2, top=point[1] - ih // 2)
                labels.append((str(vehicle), point))
            draw_vehicle_labels(frame, labels, font_size=max(8, round(76 * scale)), font_path=DEFAULT_FONT)
            writer.write(frame)
    finally:
        writer.release()
