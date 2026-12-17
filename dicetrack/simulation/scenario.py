"""Synthetic scenarios with ground truth: scripted glass motion + "true" die motion.

The ground-truth die is simulated with the same Newtonian model but with a
finer time step, its own (randomly drawn) parameters and stochastic forcing,
i.e. the predictor never knows the true parameters.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from ..config import AppConfig
from ..physics import DieParams, DieState, PhysicsEngine


@dataclass
class ScenarioSpec:
    duration_s: float = 6.0
    seed: int = 0
    n_moves: int = 4
    allow_shake: bool = True
    hide_die_when_moving: bool = True     # die becomes invisible once the glass moves
    max_speed_mm_s: float = 900.0
    margin_mm: float = 60.0
    final_rest_s: float = 1.2


@dataclass
class Scenario:
    spec: ScenarioSpec
    dt: float
    t: np.ndarray                    # (T,)
    glass: np.ndarray                # (T, 2)
    die: np.ndarray                  # (T, 2)
    die_angle: np.ndarray            # (T,) rad
    collisions: List[Tuple[float, float]]   # (time, normal speed)
    hide_from: float                 # die invisible from this time on
    true_params: DieParams
    segments: List[Tuple[str, float, float]] = field(default_factory=list)

    def at(self, t: float) -> Tuple[np.ndarray, np.ndarray, float]:
        i = int(np.clip(round(t / self.dt), 0, len(self.t) - 1))
        return self.glass[i], self.die[i], float(self.die_angle[i])

    @property
    def final_die(self) -> np.ndarray:
        return self.die[-1]

    @property
    def last_motion_end(self) -> float:
        ends = [e for kind, s, e in self.segments if kind != "pause"]
        return max(ends) if ends else 0.0


def _min_jerk(s: np.ndarray) -> np.ndarray:
    return 10 * s ** 3 - 15 * s ** 4 + 6 * s ** 5


def generate_glass_path(cfg: AppConfig, spec: ScenarioSpec, rng: np.random.Generator, dt: float):
    W, H = cfg.surface.width_mm, cfg.surface.height_mm
    m = spec.margin_mm
    n = int(round(spec.duration_s / dt)) + 1
    t = np.arange(n) * dt
    path = np.zeros((n, 2))
    pos = np.array([rng.uniform(m, W - m), rng.uniform(m, H - m)])
    cur = 0.0
    segments: List[Tuple[str, float, float]] = []
    pieces = []   # (t0, t1, fn)

    def add(kind, dur, fn):
        nonlocal cur
        pieces.append((cur, cur + dur, fn))
        segments.append((kind, cur, cur + dur))
        cur += dur

    p0 = pos.copy()
    add("pause", rng.uniform(0.5, 0.8), lambda s, p=p0: p)
    budget = spec.duration_s - spec.final_rest_s
    for _ in range(spec.n_moves):
        if cur >= budget - 0.3:
            break
        if spec.allow_shake and rng.random() < 0.35:
            amp = rng.uniform(12, 28)
            freq = rng.uniform(2.5, 4.5)
            ang = rng.uniform(0, np.pi)
            d = np.array([np.cos(ang), np.sin(ang)])
            dur = min(rng.uniform(0.6, 1.1), budget - cur)
            cycles = max(1, int(dur * freq))
            dur = cycles / freq
            base = pos.copy()
            add("shake", dur, lambda s, b=base, d=d, a=amp, c=cycles: b + d * a * np.sin(2 * np.pi * c * s) *
                np.sin(np.pi * s))
        else:
            for _try in range(20):
                ang = rng.uniform(0, 2 * np.pi)
                dist = rng.uniform(40, 150)
                target = pos + dist * np.array([np.cos(ang), np.sin(ang)])
                if m <= target[0] <= W - m and m <= target[1] <= H - m:
                    break
            else:
                target = np.array([W / 2, H / 2])
            dist = np.linalg.norm(target - pos)
            dur = max(0.2, 1.875 * dist / rng.uniform(0.4, 1.0) / spec.max_speed_mm_s)
            dur = min(dur, max(budget - cur, 0.2))
            a, b = pos.copy(), target.copy()
            add("move", dur, lambda s, a=a, b=b: a + (b - a) * _min_jerk(s))
            pos = target
        p = pos.copy()
        add("pause", rng.uniform(0.15, 0.5), lambda s, p=p: p)
    last = pos.copy()
    for i, ti in enumerate(t):
        val = last
        for (a0, a1, fn) in pieces:
            if a0 <= ti < a1:
                val = fn((ti - a0) / (a1 - a0))
                break
        path[i] = val
    return t, path, segments


def generate_scenario(cfg: AppConfig, spec: Optional[ScenarioSpec] = None, dt: float = 0.0005) -> Scenario:
    spec = spec or ScenarioSpec()
    rng = np.random.default_rng(spec.seed)
    t, glass, segments = generate_glass_path(cfg, spec, rng, dt)
    engine = PhysicsEngine(cfg.physics, cfg.glass.inner_radius_mm, cfg.dice.edge_mm)
    params = DieParams.sample(cfg.physics, cfg.dice.edge_mm, 1, rng)
    lim = cfg.glass.inner_radius_mm - params.radius[0]
    r = lim * np.sqrt(rng.random()) * 0.9
    a = rng.uniform(0, 2 * np.pi)
    state = DieState.at(glass[0] + r * np.array([np.cos(a), np.sin(a)]))
    die = np.zeros_like(glass)
    ang = np.zeros(len(t))
    die[0] = state.pos[0]
    collisions: List[Tuple[float, float]] = []
    theta = rng.uniform(0, np.pi / 2)
    for i in range(1, len(t)):
        gv = (glass[i] - glass[i - 1]) / dt
        info = engine.step(state, params, glass[i], gv, dt, rng)
        if info.hit[0] and info.normal_speed[0] > 30.0:
            collisions.append((float(t[i]), float(info.normal_speed[0])))
        theta += state.omega[0] * dt
        die[i] = state.pos[0]
        ang[i] = theta
    hide_from = segments[1][1] if (spec.hide_die_when_moving and len(segments) > 1) else np.inf
    return Scenario(spec, dt, t, glass, die, ang, collisions, hide_from, params, segments)
