"""Monte-Carlo prediction of the final resting position.

From the current particle cloud a subset is drawn according to the particle
weights.  For each sample the future glass motion is extrapolated (constant
direction, sampled deceleration until standstill) and the physics engine is run
until every hypothesis has come to rest.  The distribution of the resting
positions is summarised by:

* weighted mean and covariance -> 1 sigma / 2 sigma uncertainty ellipse
* **mode** (most probable position) from a 2-D histogram smoothed with a
  Gaussian kernel (kernel density estimate on a grid)
* **confidence** = probability mass within ``confidence_radius_mm`` of the mode
* radii around the mode containing 50 % / 90 % of the probability mass
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import List, Optional

import cv2
import numpy as np

from ..config import AppConfig
from ..physics import DieParams, DieState, PhysicsEngine
from ..timebase import now
from .particle_filter import systematic_resample


@dataclass
class Prediction:
    t: float                                  # time of the snapshot
    final_positions: np.ndarray               # (M, 2)
    mean: np.ndarray
    cov: np.ndarray
    mode: np.ndarray
    confidence: float
    r50: float
    r90: float
    ellipse_axes: np.ndarray                  # 2-sigma semi axes (mm)
    ellipse_angle_deg: float
    glass_final: np.ndarray
    trajectories: List[np.ndarray] = field(default_factory=list)   # each (T, 2)
    sim_time_s: float = 0.0
    compute_ms: float = 0.0

    @property
    def relative_to_glass(self) -> np.ndarray:
        return self.mode - self.glass_final


def summarize(final: np.ndarray, cell_mm: float, conf_radius: float) -> dict:
    mean = final.mean(axis=0)
    cov = np.cov(final.T) if len(final) > 1 else np.eye(2) * 1e-6
    cov = cov + np.eye(2) * 1e-6
    lo = final.min(axis=0) - 3 * cell_mm
    hi = final.max(axis=0) + 3 * cell_mm
    nb = np.maximum(((hi - lo) / cell_mm).astype(int), 3)
    nb = np.minimum(nb, 400)
    H, xe, ye = np.histogram2d(final[:, 0], final[:, 1], bins=(int(nb[0]), int(nb[1])),
                               range=[[lo[0], hi[0]], [lo[1], hi[1]]])
    sigma_cells = max(1.0, 0.5 * conf_radius / cell_mm)
    Hs = cv2.GaussianBlur(H.astype(np.float32), (0, 0), sigma_cells)
    ix, iy = np.unravel_index(int(np.argmax(Hs)), Hs.shape)
    mode = np.array([(xe[ix] + xe[ix + 1]) / 2, (ye[iy] + ye[iy + 1]) / 2])
    d = np.linalg.norm(final - mode, axis=1)
    confidence = float(np.mean(d <= conf_radius))
    r50 = float(np.percentile(d, 50))
    r90 = float(np.percentile(d, 90))
    evals, evecs = np.linalg.eigh(cov)
    evals = np.maximum(evals, 0)
    axes = 2.0 * np.sqrt(evals[::-1])
    major = evecs[:, 1]
    angle = float(np.degrees(np.arctan2(major[1], major[0])))
    return dict(mean=mean, cov=cov, mode=mode, confidence=confidence, r50=r50, r90=r90,
                axes=axes, angle=angle)


class FinalPositionPredictor:
    def __init__(self, cfg: AppConfig, seed: Optional[int] = None):
        self.cfg = cfg
        self.engine = PhysicsEngine(cfg.physics, cfg.glass.inner_radius_mm, cfg.dice.edge_mm)
        self.rng = np.random.default_rng(seed)

    def predict(self, state: DieState, params: DieParams, weights: np.ndarray,
                glass_pos: np.ndarray, glass_vel: np.ndarray, t: float) -> Prediction:
        t_start = now()
        pc = self.cfg.prediction
        m = min(pc.rollout_particles, state.n)
        idx = systematic_resample(weights / weights.sum(), m, self.rng)
        st = state.take(idx)
        pr = params.take(idx)
        gv = np.asarray(glass_vel, float)
        if np.hypot(*gv) < self.cfg.glass.moving_speed_mm_s:
            gv = np.zeros(2)
        decel = np.maximum(self.rng.normal(pc.glass_stop_decel, pc.glass_stop_decel_std, m), 300.0)
        n_rec = min(pc.num_display_trajectories, m)
        rec_idx = np.arange(n_rec)
        final, sim_t, traj = self.engine.rollout_to_rest(st, pr, glass_pos, gv, decel, pc.rollout_max_time_s,
                                                         pc.rollout_substep_s, self.rng, rec_idx)
        fpos = final.pos
        s = summarize(fpos, pc.histogram_cell_mm, pc.confidence_radius_mm)
        speed = np.hypot(*gv)
        glass_final = np.asarray(glass_pos, float) + (gv / max(speed, 1e-9)) * (speed ** 2 / (2 * pc.glass_stop_decel)) \
            if speed > 0 else np.asarray(glass_pos, float).copy()
        trajectories = [np.array([p[i] for p in traj]) for i in range(n_rec)]
        return Prediction(t=t, final_positions=fpos, mean=s["mean"], cov=s["cov"], mode=s["mode"],
                          confidence=s["confidence"], r50=s["r50"], r90=s["r90"], ellipse_axes=s["axes"],
                          ellipse_angle_deg=s["angle"], glass_final=glass_final, trajectories=trajectories,
                          sim_time_s=sim_t, compute_ms=(now() - t_start) * 1000.0)


class PredictionWorker:
    """Runs :class:`FinalPositionPredictor` asynchronously at a limited rate so
    that the frame loop is never blocked by the forward simulation."""

    def __init__(self, predictor: FinalPositionPredictor, rate_hz: float):
        self.predictor = predictor
        self.period = 1.0 / max(rate_hz, 0.1)
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._job = None
        self.result: Optional[Prediction] = None
        self._running = True
        self._last_submit = -1e9
        self._thread = threading.Thread(target=self._loop, name="prediction", daemon=True)
        self._thread.start()

    def submit(self, state: DieState, params: DieParams, weights: np.ndarray, glass_pos, glass_vel, t: float,
               force: bool = False) -> bool:
        tn = now()
        if not force and tn - self._last_submit < self.period:
            return False
        with self._lock:
            self._job = (state.copy(), params.copy(), weights.copy(), np.array(glass_pos, float),
                         np.array(glass_vel, float), t)
        self._last_submit = tn
        self._event.set()
        return True

    def _loop(self) -> None:
        while self._running:
            self._event.wait(0.2)
            self._event.clear()
            with self._lock:
                job, self._job = self._job, None
            if job is None:
                continue
            try:
                res = self.predictor.predict(*job)
            except Exception as exc:  # pragma: no cover - defensive
                print(f"[prediction] error: {exc}")
                continue
            self.result = res

    def stop(self) -> None:
        self._running = False
        self._event.set()
        self._thread.join(timeout=1.0)
