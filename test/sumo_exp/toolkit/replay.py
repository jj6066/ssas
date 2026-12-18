"""Replay observations as markers, never as simulated drivers."""

import os
import sys
import time
from pathlib import Path
from engine import executable, folder, save, table


def replay(model, base, gui, start, end, rate):
    frames = [
        ts
        for ts in model.frames
        if (start is None or float(ts.get("time")) >= start)
        and (end is None or float(ts.get("time")) <= end)
    ]
    if not frames:
        raise ValueError("區間無觀測")
    out = folder(base, "observed")
    rows = [
        dict(
            time_s=ts.get("time"),
            id=v.get("id"),
            x_m=v.get("x"),
            y_m=v.get("y"),
            angle_deg=v.get("angle"),
            speed_mps=v.get("speed"),
        )
        for ts in frames
        for v in ts
    ]
    if not rows:
        raise ValueError("無車輛")
    table(out / "observed.csv", rows)
    save(
        out / "source.json",
        dict(
            run=model.run,
            sha256=model.sha,
            excluded=model.excluded,
            frames=len(frames),
            points=len(rows),
            rate=rate,
            start=start,
            end=end,
        ),
    )
    if not gui:
        return
    if os.getenv("SUMO_HOME"):
        sys.path.append(str(Path(os.environ["SUMO_HOME"]) / "tools"))
    try:
        import traci
    except ImportError:
        raise ValueError("請將 SUMO_HOME 設為含 tools/traci 的 SUMO 安裝目錄")
    net = out / "net.xml"
    net.write_bytes(model.net)
    first = float(frames[0].get("time"))
    traci.start(
        [
            executable(True),
            "-n",
            str(net),
            "--begin",
            str(round(first, 3)),
            "--step-length",
            "0.001",
            "--start",
            "--quit-on-end",
            "--no-step-log",
        ]
    )
    try:
        active = set()
        clock = time.monotonic()
        for ts in frames:
            t = float(ts.get("time"))
            time.sleep(max(0, clock + (t - first) / rate - time.monotonic()))
            now = {v.get("id") for v in ts}
            for uid in active - now:
                traci.poi.remove(uid)
            for v in ts:
                uid = v.get("id")
                xy = float(v.get("x")), float(v.get("y"))
                if uid in active:
                    traci.poi.setPosition(uid, *xy)
                else:
                    traci.poi.add(uid, *xy, (230, 45, 30, 255), width=1, height=1)
            active = now
            traci.simulationStep(round(t, 3) + 0.001)
    finally:
        traci.close()
