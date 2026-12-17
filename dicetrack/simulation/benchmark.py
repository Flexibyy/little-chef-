"""Offline accuracy benchmark on simulated die movements.

For every scenario (different glass motion, different "true" physical
parameters) the complete chain - rendering -> calibration -> vision -> audio
DSP -> particle filter -> Monte-Carlo prediction - is executed with exact
timestamps.  Reported per scenario:

* ``err_during``  - error of the prediction made *while* the last glass
  movement is still in progress (at 70 % of the movement)
* ``err_stop``    - error when the glass has just stopped
* ``err_final``   - error of the final prediction
* ``baseline``    - error of the naive guess "die lies at the glass centre"
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import List, Optional

import numpy as np

from ..calibration import SurfaceCalibration, capture_background, detect_surface_corners
from ..config import AppConfig
from ..pipeline import TrackingPipeline
from .scenario import ScenarioSpec
from .sources import AudioFromWorld, SimulatedWorld


@dataclass
class BenchResult:
    seed: int
    err_during: float
    err_stop: float
    err_final: float
    baseline: float
    confidence: float
    r90: float
    ms_per_frame: float
    audio_events: int
    collisions: int


def calibrate_world(cfg: AppConfig, world: SimulatedWorld) -> SurfaceCalibration:
    empty = [world.renderer.render(None, None) for _ in range(5)]
    corners = detect_surface_corners(empty[0])
    if corners is None:
        raise RuntimeError("automatic calibration failed on synthetic image")
    cal = SurfaceCalibration(corners, cfg.surface.width_mm, cfg.surface.height_mm, cfg.surface.px_per_mm,
                             world.frame_size)
    cal.background = capture_background(empty, cal)
    return cal


def run_scenario(cfg: AppConfig, seed: int, use_audio: bool = True, spec: Optional[ScenarioSpec] = None,
                 fps: float = 60.0) -> BenchResult:
    world = SimulatedWorld(cfg, seed=seed, fps=fps, realtime=False, loop=False, with_audio=use_audio, spec=spec)
    cal = calibrate_world(cfg, world)
    pipe = TrackingPipeline(cfg, cal, AudioFromWorld(world) if use_audio else None,
                            synchronous_prediction=True, seed=seed + 7)
    sc = world.scenario
    moves = [s for s in sc.segments if s[0] != "pause"]
    last = moves[-1] if moves else ("pause", 0.0, 0.0)
    t_during = last[1] + 0.7 * (last[2] - last[1])
    t_stop = last[2] + 0.02
    err_during = err_stop = np.nan
    world.start()
    n = 0
    n_audio = 0
    t0 = time.perf_counter()
    try:
        while True:
            f = world.read()
            if f is None:
                break
            res = pipe.process(f)
            n += 1
            n_audio += sum(1 for e in res.audio_events if e.kind == "glass_impact")
            ts = world.scenario_time(f.t)
            if np.isnan(err_during) and ts >= t_during and res.prediction is not None:
                p = pipe.predict_now()
                err_during = float(np.linalg.norm(p.mode - sc.final_die))
            if np.isnan(err_stop) and ts >= t_stop and res.prediction is not None:
                p = pipe.predict_now()
                err_stop = float(np.linalg.norm(p.mode - sc.final_die))
        ms = (time.perf_counter() - t0) / max(n, 1) * 1000
        p = pipe.predict_now()
    finally:
        pipe.close()
    return BenchResult(seed, err_during, err_stop, float(np.linalg.norm(p.mode - sc.final_die)),
                       float(np.linalg.norm(sc.glass[-1] - sc.final_die)), p.confidence, p.r90, ms, n_audio,
                       sum(1 for c in sc.collisions if c[1] > 60))


def run_benchmark(cfg: AppConfig, n: int = 10, start_seed: int = 100, use_audio: bool = True,
                  verbose: bool = True) -> List[BenchResult]:
    results = []
    if verbose:
        print(f"{'seed':>5} {'during':>8} {'stop':>8} {'final':>8} {'baseline':>9} {'conf':>6} {'r90':>6}"
              f" {'ms/frm':>7} {'audio':>6} {'coll':>5}")
    for s in range(start_seed, start_seed + n):
        r = run_scenario(cfg, s, use_audio)
        results.append(r)
        if verbose:
            print(f"{r.seed:5d} {r.err_during:8.1f} {r.err_stop:8.1f} {r.err_final:8.1f} {r.baseline:9.1f}"
                  f" {100 * r.confidence:5.0f}% {r.r90:6.1f} {r.ms_per_frame:7.1f} {r.audio_events:6d}"
                  f" {r.collisions:5d}")
    if verbose and results:
        arr = lambda k: np.array([getattr(r, k) for r in results])
        print("-" * 78)
        for k in ("err_during", "err_stop", "err_final", "baseline"):
            v = arr(k)
            print(f"{k:>11}: mean {np.nanmean(v):6.1f} mm   median {np.nanmedian(v):6.1f} mm   max {np.nanmax(v):6.1f} mm")
        within = np.mean(arr("err_final") <= cfg.dice.edge_mm / 2)
        print(f"final error <= half die edge ({cfg.dice.edge_mm / 2:.0f} mm): {100 * within:.0f} % of scenarios")
    return results
