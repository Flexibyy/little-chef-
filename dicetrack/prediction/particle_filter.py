"""Physics based particle filter for the hidden die.

Every particle is one complete hypothesis: die state (position, velocity,
spin) **and** its own physical parameters (friction, restitution, wall
friction, effective radius).  This realises the Monte-Carlo treatment of the
uncertain parameters: hypotheses whose parameters explain the observations
survive resampling, the others die out.

Per video frame:

1. **Propagation** - all particles are simulated by the physics engine while
   the glass moves from its previous to its current (Kalman filtered) position.
   Every wall collision is stored in a small per-particle ring buffer
   (time, relative impact speed).
2. **Vision update** - if the die is visible, weights are multiplied with a
   Gaussian likelihood of the detected position.
3. **Audio update** - glass-impact events detected by the DSP are compared with
   the simulated collisions:  ``L = hit_likelihood`` if the particle had an
   audible collision within +-``audio_window_s`` of the audio event, else
   ``miss_likelihood``.  Loud simulated impacts without any audio event are
   penalised mildly (``silent_penalty``).  Audio therefore refines, but never
   dominates, the physical estimate.
4. **Resampling** - systematic resampling when the effective sample size
   drops below ``resample_ess_ratio * N``; parameters receive a small jitter
   (regularised particle filter) to keep diversity.
"""
from __future__ import annotations

from typing import List, Optional, Sequence

import numpy as np

from ..config import AppConfig
from ..physics import CollisionInfo, DieParams, DieState, PhysicsEngine


def systematic_resample(weights: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    positions = (rng.random() + np.arange(n)) / n
    cs = np.cumsum(weights)
    cs[-1] = 1.0
    return np.searchsorted(cs, positions)


class ParticleFilter:
    IMPACT_SLOTS = 6

    def __init__(self, cfg: AppConfig, rng: Optional[np.random.Generator] = None):
        self.cfg = cfg
        self.rng = rng or np.random.default_rng(cfg.random_seed)
        self.engine = PhysicsEngine(cfg.physics, cfg.glass.inner_radius_mm, cfg.dice.edge_mm)
        self.n = cfg.prediction.num_particles
        self.state: Optional[DieState] = None
        self.params: Optional[DieParams] = None
        self.weights = np.full(self.n, 1.0 / self.n)
        self.impact_t = np.full((self.n, self.IMPACT_SLOTS), -np.inf)
        self.impact_v = np.zeros((self.n, self.IMPACT_SLOTS))
        self._ptr = np.zeros(self.n, dtype=int)
        self.audio_eval_t: Optional[float] = None
        self.collision_rate = 0.0
        self.last_resampled = False

    # --------------------------------------------------------------- setup
    @property
    def initialized(self) -> bool:
        return self.state is not None

    def _reset_buffers(self) -> None:
        self.weights = np.full(self.n, 1.0 / self.n)
        self.impact_t = np.full((self.n, self.IMPACT_SLOTS), -np.inf)
        self.impact_v = np.zeros((self.n, self.IMPACT_SLOTS))
        self._ptr = np.zeros(self.n, dtype=int)

    def initialize_at(self, position_mm: Sequence[float], std_mm: Optional[float] = None,
                      glass_center: Optional[np.ndarray] = None) -> None:
        std = self.cfg.prediction.init_position_std_mm if std_mm is None else std_mm
        pos = np.asarray(position_mm, float) + self.rng.normal(0.0, std, (self.n, 2))
        self.state = DieState(pos, np.zeros((self.n, 2)), np.zeros(self.n))
        self.params = DieParams.sample(self.cfg.physics, self.cfg.dice.edge_mm, self.n, self.rng)
        self._reset_buffers()
        if glass_center is not None:
            self.engine.enforce_inside(self.state, self.params, np.asarray(glass_center, float))

    def initialize_uniform(self, glass_center: np.ndarray) -> None:
        """No prior knowledge: uniform distribution over the admissible disc."""
        self.params = DieParams.sample(self.cfg.physics, self.cfg.dice.edge_mm, self.n, self.rng)
        rmax = np.maximum(self.engine.R - self.params.radius, 0.0)
        r = rmax * np.sqrt(self.rng.random(self.n))
        a = self.rng.uniform(0, 2 * np.pi, self.n)
        pos = np.asarray(glass_center, float) + np.stack([r * np.cos(a), r * np.sin(a)], axis=1)
        self.state = DieState(pos, np.zeros((self.n, 2)), np.zeros(self.n))
        self._reset_buffers()

    # ---------------------------------------------------------- propagation
    def _record(self, t: float, info: CollisionInfo) -> None:
        idx = np.nonzero(info.hit & (info.normal_speed > 0.3 * self.cfg.prediction.audible_impact_speed))[0]
        if idx.size == 0:
            return
        slot = self._ptr[idx]
        self.impact_t[idx, slot] = t
        self.impact_v[idx, slot] = info.normal_speed[idx]
        self._ptr[idx] = (slot + 1) % self.IMPACT_SLOTS

    def propagate(self, glass_prev: np.ndarray, glass_now: np.ndarray, t_prev: float, t_now: float) -> None:
        if not self.initialized or t_now <= t_prev:
            return
        before = self._ptr.copy()
        # cap very long gaps (dropped frames) to keep the CPU budget bounded
        t0 = max(t_prev, t_now - 0.25)
        self.engine.simulate_interval(self.state, self.params, glass_prev, glass_now, t0, t_now,
                                      rng=self.rng, on_collision=self._record)
        hits = np.sum(self.weights * (self._ptr != before))
        self.collision_rate = 0.8 * self.collision_rate + 0.2 * float(hits)

    # -------------------------------------------------------------- updates
    def _normalize(self, likelihood: np.ndarray) -> None:
        w = self.weights * likelihood
        s = w.sum()
        if not np.isfinite(s) or s <= 1e-300:
            self.weights = np.full(self.n, 1.0 / self.n)    # filter divergence -> reset weights
        else:
            self.weights = w / s
        self.maybe_resample()

    def update_die_measurement(self, z_mm: np.ndarray, std_mm: float) -> None:
        if not self.initialized:
            return
        d2 = np.sum((self.state.pos - np.asarray(z_mm, float)) ** 2, axis=1)
        # heavy-tailed (Gaussian + uniform) likelihood is robust to false detections
        lik = np.exp(-0.5 * d2 / std_mm ** 2) + 1e-4
        self._normalize(lik)
        # the die is seen: velocities of particles far from the measurement are irrelevant,
        # pull a fraction towards the measurement to avoid depletion
        if self.effective_sample_size() < 0.1 * self.n:
            self.initialize_at(z_mm, std_mm)

    def apply_audio_evidence(self, events: List, t_eval: float) -> int:
        """Use audio impact events up to ``t_eval``; returns number of events used."""
        if not self.initialized:
            self.audio_eval_t = t_eval
            return 0
        pc = self.cfg.prediction
        if self.audio_eval_t is None:
            self.audio_eval_t = t_eval
            return 0
        t0, t1 = self.audio_eval_t, t_eval
        if t1 <= t0:
            return 0
        self.audio_eval_t = t1
        w = pc.audio_window_s
        ev_times = np.array([e.t for e in events if e.kind == "glass_impact" and t0 <= e.t < t1])
        audible = self.impact_v >= pc.audible_impact_speed
        lik = np.ones(self.n)
        for te in ev_times:
            match = np.any(audible & (np.abs(self.impact_t - te) <= w), axis=1)
            lik *= np.where(match, pc.audio_hit_likelihood, pc.audio_miss_likelihood)
        # loud simulated impacts in [t0, t1) without a matching audio event
        loud = (self.impact_v >= 2.0 * pc.audible_impact_speed) & (self.impact_t >= t0) & (self.impact_t < t1)
        if np.any(loud):
            if ev_times.size:
                dt = np.min(np.abs(self.impact_t[..., None] - ev_times[None, None, :]), axis=2)
                unmatched = loud & (dt > w)
            else:
                unmatched = loud
            lik *= np.where(np.any(unmatched, axis=1), pc.silent_penalty, 1.0)
        if ev_times.size or np.any(lik != 1.0):
            self._normalize(lik)
        return int(ev_times.size)

    # ------------------------------------------------------------ resampling
    def effective_sample_size(self) -> float:
        return float(1.0 / np.sum(self.weights ** 2))

    def maybe_resample(self, force: bool = False) -> bool:
        self.last_resampled = False
        if not self.initialized:
            return False
        if not force and self.effective_sample_size() >= self.cfg.prediction.resample_ess_ratio * self.n:
            return False
        idx = systematic_resample(self.weights, self.n, self.rng)
        self.state = self.state.take(idx)
        self.params = self.params.take(idx)
        self.params.jitter(self.cfg.physics, self.cfg.dice.edge_mm, self.cfg.prediction.param_jitter, self.rng)
        self.state.pos += self.rng.normal(0.0, 0.3, self.state.pos.shape)
        self.impact_t = self.impact_t[idx]
        self.impact_v = self.impact_v[idx]
        self._ptr = self._ptr[idx]
        self.weights = np.full(self.n, 1.0 / self.n)
        self.last_resampled = True
        return True

    # ------------------------------------------------------------- estimates
    def mean(self) -> Optional[np.ndarray]:
        if not self.initialized:
            return None
        return np.average(self.state.pos, axis=0, weights=self.weights)

    def covariance(self) -> Optional[np.ndarray]:
        if not self.initialized:
            return None
        m = self.mean()
        d = self.state.pos - m
        return (d * self.weights[:, None]).T @ d

    def mean_speed(self) -> float:
        if not self.initialized:
            return 0.0
        return float(np.sum(self.state.speed() * self.weights))
