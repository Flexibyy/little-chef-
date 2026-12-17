"""Vectorised 2-D rigid body physics of a die trapped under an upside-down glass.

The engine is completely independent of vision, audio and user interface.  It
simulates *N* hypotheses ("particles") of the die at once using NumPy arrays,
which makes Monte-Carlo simulation cheap on a CPU.

Model (top view, table plane, units mm / s):

* The die is a point mass ``m`` with position ``p``, velocity ``v`` and yaw
  rate ``omega`` (rotation about the vertical axis).  Newton's second law
  ``m * a = sum(F)`` is integrated with semi-implicit (symplectic) Euler.
* Table friction (Coulomb):  ``a_f = -mu_eff * g * v/|v|`` where
  ``mu_eff = mu + mu_tumble * s(|v|)`` grows smoothly with speed to model the
  additional energy loss of a tumbling die.  Friction can never reverse the
  velocity: if ``|a_f| dt > |v|`` the die stops (static friction).
* Linear viscous damping ``-c * v`` models air drag / micro slip.
* An optional stochastic acceleration models unmodelled tumbling effects; it
  is used by the Monte-Carlo prediction to spread the hypotheses.
* The glass is a moving circular wall with inner radius ``R``.  The die is a
  disc with effective radius ``r`` (between half edge and half diagonal of the
  cube, depending on its unknown orientation), so the centre of the die must
  satisfy ``|p - c| <= R - r``.
* Collisions are resolved with impulses in the frame of the moving wall:
  the relative normal velocity is reversed and scaled by the restitution
  ``e``; a tangential Coulomb friction impulse (``|Jt| <= mu_w * Jn``)
  transfers momentum into the die's spin, conserving the impulse balance
  ``m * dv = J`` and ``I * domega = r x J``.
* Penetration is removed by projecting the die back onto the admissible disc
  (position correction), which also yields stable resting contact while the
  glass pushes the die.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import numpy as np

from ..config import PhysicsConfig


# --------------------------------------------------------------------------
# Data containers
# --------------------------------------------------------------------------
@dataclass
class DieParams:
    """Per-particle physical parameters (all arrays of shape ``(N,)``)."""

    mu: np.ndarray
    mu_tumble: np.ndarray
    restitution: np.ndarray
    mu_wall: np.ndarray
    radius: np.ndarray

    @property
    def n(self) -> int:
        return int(self.mu.shape[0])

    def copy(self) -> "DieParams":
        return DieParams(self.mu.copy(), self.mu_tumble.copy(), self.restitution.copy(),
                         self.mu_wall.copy(), self.radius.copy())

    def take(self, idx: np.ndarray) -> "DieParams":
        return DieParams(self.mu[idx], self.mu_tumble[idx], self.restitution[idx],
                         self.mu_wall[idx], self.radius[idx])

    @staticmethod
    def nominal(cfg: PhysicsConfig, edge_mm: float, n: int = 1) -> "DieParams":
        r = 0.5 * (cfg.radius_min_factor + cfg.radius_max_factor) * edge_mm
        return DieParams(
            mu=np.full(n, cfg.mu_table),
            mu_tumble=np.full(n, cfg.mu_tumble_extra),
            restitution=np.full(n, cfg.restitution_wall),
            mu_wall=np.full(n, cfg.mu_wall),
            radius=np.full(n, r),
        )

    @staticmethod
    def sample(cfg: PhysicsConfig, edge_mm: float, n: int, rng: np.random.Generator) -> "DieParams":
        """Draw plausible parameter sets for Monte-Carlo simulation."""
        mu = np.clip(rng.normal(cfg.mu_table, cfg.mu_table_std, n), 0.05, 1.2)
        mu_t = np.clip(rng.normal(cfg.mu_tumble_extra, 0.3 * cfg.mu_tumble_extra + 1e-9, n), 0.0, 2.0)
        e = np.clip(rng.normal(cfg.restitution_wall, cfg.restitution_wall_std, n), 0.0, 0.95)
        mw = np.clip(rng.normal(cfg.mu_wall, cfg.mu_wall_std, n), 0.0, 1.0)
        r = rng.uniform(cfg.radius_min_factor, cfg.radius_max_factor, n) * edge_mm
        return DieParams(mu, mu_t, e, mw, r)

    def jitter(self, cfg: PhysicsConfig, edge_mm: float, scale: float, rng: np.random.Generator) -> None:
        """Regularisation noise applied after resampling (keeps diversity)."""
        n = self.n
        self.mu = np.clip(self.mu + rng.normal(0, scale * 2.0 * cfg.mu_table_std, n), 0.05, 1.2)
        self.restitution = np.clip(self.restitution + rng.normal(0, scale * 2.0 * cfg.restitution_wall_std, n), 0.0, 0.95)
        self.mu_wall = np.clip(self.mu_wall + rng.normal(0, scale * 2.0 * cfg.mu_wall_std, n), 0.0, 1.0)
        self.radius = np.clip(self.radius + rng.normal(0, scale * edge_mm, n),
                              cfg.radius_min_factor * edge_mm, cfg.radius_max_factor * edge_mm)


@dataclass
class DieState:
    """Kinematic state of N die hypotheses."""

    pos: np.ndarray            # (N, 2) mm
    vel: np.ndarray            # (N, 2) mm/s
    omega: np.ndarray          # (N,)  rad/s
    acc: np.ndarray = field(default=None)  # (N, 2) last acceleration (diagnostic)

    def __post_init__(self) -> None:
        if self.acc is None:
            self.acc = np.zeros_like(self.pos)

    @property
    def n(self) -> int:
        return int(self.pos.shape[0])

    @staticmethod
    def at(position: Tuple[float, float], n: int = 1) -> "DieState":
        pos = np.tile(np.asarray(position, dtype=float), (n, 1))
        return DieState(pos, np.zeros((n, 2)), np.zeros(n))

    def copy(self) -> "DieState":
        return DieState(self.pos.copy(), self.vel.copy(), self.omega.copy(), self.acc.copy())

    def take(self, idx: np.ndarray) -> "DieState":
        return DieState(self.pos[idx].copy(), self.vel[idx].copy(), self.omega[idx].copy(), self.acc[idx].copy())

    def speed(self) -> np.ndarray:
        return np.hypot(self.vel[:, 0], self.vel[:, 1])


@dataclass
class CollisionInfo:
    """Collisions of one integration step."""

    hit: np.ndarray            # (N,) bool
    normal_speed: np.ndarray   # (N,) relative normal impact speed (mm/s), 0 if no hit
    impulse: np.ndarray        # (N,) normal impulse per unit mass (mm/s)


# --------------------------------------------------------------------------
# Engine
# --------------------------------------------------------------------------
class PhysicsEngine:
    def __init__(self, cfg: PhysicsConfig, glass_inner_radius_mm: float, die_edge_mm: float):
        self.cfg = cfg
        self.R = float(glass_inner_radius_mm)
        self.edge = float(die_edge_mm)
        # moment of inertia per mass of a cube about its vertical axis: I/m = a^2 / 6
        self.inertia_per_mass = die_edge_mm ** 2 / 6.0

    # ------------------------------------------------------------------ step
    def step(self, state: DieState, params: DieParams, glass_pos: np.ndarray, glass_vel: np.ndarray,
             dt: float, rng: Optional[np.random.Generator] = None,
             random_accel: Optional[float] = None) -> CollisionInfo:
        """Advance all hypotheses by ``dt``.

        ``glass_pos`` / ``glass_vel`` are the glass centre and velocity at the *end*
        of the step, shape ``(2,)`` (common to all particles) or ``(N, 2)``.
        """
        cfg = self.cfg
        g = cfg.gravity
        v = state.vel
        speed = np.hypot(v[:, 0], v[:, 1])
        moving = speed > 1e-9

        # --- forces: Coulomb friction (+ tumbling) and viscous damping --------
        x = np.clip(speed / max(cfg.tumble_speed, 1e-6), 0.0, 3.0)
        tumble = x * x / (1.0 + x * x)                     # smooth 0..1 transition
        mu_eff = params.mu + params.mu_tumble * tumble
        decel = mu_eff * g + cfg.viscous_damping * speed   # magnitude (mm/s^2)
        dv = np.minimum(decel * dt, speed)                 # cannot reverse direction
        safe_speed = np.where(moving, speed, 1.0)
        dir_ = v / safe_speed[:, None]
        acc = -dir_ * (dv / dt)[:, None]

        # --- stochastic forcing (unmodelled tumbling), only while moving ------
        ra = cfg.random_accel if random_accel is None else random_accel
        if rng is not None and ra > 0:
            factor = np.clip(speed / max(cfg.tumble_speed, 1e-6), 0.0, 1.0)[:, None]
            acc = acc + rng.normal(0.0, ra, size=v.shape) * factor

        v_new = v + acc * dt
        p_new = state.pos + v_new * dt

        # --- spin decays with table friction torque ---------------------------
        w = state.omega
        ang_decel = params.mu * g * (0.5 * self.edge) / self.inertia_per_mass * 0.5
        w_new = np.sign(w) * np.maximum(np.abs(w) - ang_decel * dt, 0.0)

        # --- wall collision ----------------------------------------------------
        gp = np.broadcast_to(np.asarray(glass_pos, dtype=float), p_new.shape)
        gv = np.broadcast_to(np.asarray(glass_vel, dtype=float), p_new.shape)
        d = p_new - gp
        dist = np.hypot(d[:, 0], d[:, 1])
        limit = np.maximum(self.R - params.radius, 0.0)
        pen = dist > limit
        hit = np.zeros(state.n, dtype=bool)
        vn_out = np.zeros(state.n)
        jn_out = np.zeros(state.n)
        if np.any(pen):
            idx = np.nonzero(pen)[0]
            dd = d[idx]
            di = np.maximum(dist[idx], 1e-9)
            n = dd / di[:, None]
            # project back inside (position correction)
            p_new[idx] = gp[idx] + n * limit[idx, None]
            v_rel = v_new[idx] - gv[idx]
            vn = np.einsum("ij,ij->i", v_rel, n)
            closing = vn > 0.0                        # moving outward relative to wall
            if np.any(closing):
                ci = idx[closing]
                nc = n[closing]
                vnc = vn[closing]
                e = params.restitution[ci]
                # suppress bouncing for tiny velocities (resting contact)
                e = np.where(vnc < 2.0 * cfg.rest_speed, 0.0, e)
                jn = (1.0 + e) * vnc                    # normal impulse / mass
                v_c = v_new[ci] - nc * jn[:, None]
                # tangential friction impulse with spin coupling
                t = np.stack([-nc[:, 1], nc[:, 0]], axis=1)
                r = params.radius[ci]
                slip = np.einsum("ij,ij->i", v_rel[closing], t) + w_new[ci] * r
                k = 1.0 + r * r / self.inertia_per_mass      # effective inverse mass
                jt_mag = np.minimum(params.mu_wall[ci] * jn, np.abs(slip) / k)
                jt = -np.sign(slip) * jt_mag
                v_c = v_c + t * jt[:, None]
                w_new[ci] = w_new[ci] + jt * r / self.inertia_per_mass
                v_new[ci] = v_c
                hit[ci] = True
                vn_out[ci] = vnc
                jn_out[ci] = jn

        # --- rest detection -----------------------------------------------------
        sp = np.hypot(v_new[:, 0], v_new[:, 1])
        rest = (sp < cfg.rest_speed) & ~hit
        v_new[rest] = 0.0

        state.acc = (v_new - v) / dt
        state.pos = p_new
        state.vel = v_new
        state.omega = w_new
        return CollisionInfo(hit=hit, normal_speed=vn_out, impulse=jn_out)

    # -------------------------------------------------------------- intervals
    def simulate_interval(self, state: DieState, params: DieParams,
                          glass_start: np.ndarray, glass_end: np.ndarray,
                          t_start: float, t_end: float,
                          rng: Optional[np.random.Generator] = None,
                          substep: Optional[float] = None,
                          on_collision: Optional[Callable[[float, CollisionInfo], None]] = None) -> int:
        """Simulate from ``t_start`` to ``t_end`` while the glass moves linearly
        from ``glass_start`` to ``glass_end``.  Returns number of substeps."""
        T = t_end - t_start
        if T <= 0:
            return 0
        h = substep or self.cfg.substep_s
        steps = max(1, int(np.ceil(T / h)))
        dt = T / steps
        gs = np.asarray(glass_start, dtype=float)
        ge = np.asarray(glass_end, dtype=float)
        gv = (ge - gs) / T
        for k in range(1, steps + 1):
            a = k / steps
            gp = gs + (ge - gs) * a
            info = self.step(state, params, gp, gv, dt, rng)
            if on_collision is not None and np.any(info.hit):
                on_collision(t_start + k * dt, info)
        return steps

    def enforce_inside(self, state: DieState, params: DieParams, glass_pos: np.ndarray) -> None:
        """Project hypotheses that lie outside the glass back to the admissible disc."""
        d = state.pos - glass_pos
        dist = np.hypot(d[:, 0], d[:, 1])
        limit = np.maximum(self.R - params.radius, 0.0)
        out = dist > limit
        if np.any(out):
            n = d[out] / np.maximum(dist[out], 1e-9)[:, None]
            state.pos[out] = glass_pos + n * limit[out, None]

    # ---------------------------------------------------------------- rollout
    def rollout_to_rest(self, state: DieState, params: DieParams,
                        glass_pos: np.ndarray, glass_vel: np.ndarray,
                        glass_decel: np.ndarray, max_time: float, dt: float,
                        rng: Optional[np.random.Generator] = None,
                        record_idx: Optional[np.ndarray] = None,
                        record_every: int = 4) -> Tuple[DieState, float, List[np.ndarray]]:
        """Forward simulation until every hypothesis is at rest.

        The glass is extrapolated from its current state: it keeps its direction
        and decelerates with ``glass_decel`` (per particle, mm/s^2) until it stops.
        Returns the final state, the simulated duration and recorded trajectories
        (list of ``(len(record_idx), 2)`` arrays).
        """
        st = state.copy()
        n = st.n
        gp0 = np.tile(np.asarray(glass_pos, dtype=float), (n, 1))
        gv0 = np.tile(np.asarray(glass_vel, dtype=float), (n, 1))
        speed0 = np.hypot(gv0[:, 0], gv0[:, 1])
        dirv = np.where(speed0[:, None] > 1e-9, gv0 / np.maximum(speed0, 1e-9)[:, None], 0.0)
        decel = np.maximum(np.asarray(glass_decel, dtype=float), 1.0)
        t_stop = speed0 / decel
        traj: List[np.ndarray] = []
        if record_idx is not None:
            traj.append(st.pos[record_idx].copy())
        t = 0.0
        k = 0
        while t < max_time:
            t += dt
            k += 1
            tc = np.minimum(t, t_stop)
            s = speed0 * tc - 0.5 * decel * tc * tc
            gp = gp0 + dirv * s[:, None]
            gs = np.maximum(speed0 - decel * t, 0.0)
            gv = dirv * gs[:, None]
            self.step(st, params, gp, gv, dt, rng)
            if record_idx is not None and k % record_every == 0:
                traj.append(st.pos[record_idx].copy())
            if t >= t_stop.max() and not np.any(st.vel):
                break
        if record_idx is not None:
            traj.append(st.pos[record_idx].copy())
        return st, t, traj
