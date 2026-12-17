"""Unit tests of the Newtonian physics engine."""
import numpy as np
import pytest

from dicetrack.config import PhysicsConfig
from dicetrack.physics import DieParams, DieState, PhysicsEngine

R, EDGE = 36.0, 16.0


def deterministic_cfg(**kw) -> PhysicsConfig:
    cfg = PhysicsConfig(mu_tumble_extra=0.0, viscous_damping=0.0, random_accel=0.0, rest_speed=0.5)
    for k, v in kw.items():
        setattr(cfg, k, v)
    return cfg


def test_friction_stopping_distance_matches_coulomb_law():
    cfg = deterministic_cfg(mu_table=0.3)
    eng = PhysicsEngine(cfg, glass_inner_radius_mm=1e6, die_edge_mm=EDGE)   # no walls
    p = DieParams.nominal(cfg, EDGE)
    st = DieState.at((0.0, 0.0))
    v0 = 400.0
    st.vel[:] = (v0, 0.0)
    for _ in range(5000):
        eng.step(st, p, np.zeros(2), np.zeros(2), 0.0005)
        if not np.any(st.vel):
            break
    expected = v0 ** 2 / (2 * 0.3 * cfg.gravity)              # s = v^2 / (2 mu g)
    assert st.pos[0, 0] == pytest.approx(expected, rel=0.02)
    assert np.all(st.vel == 0)


def test_friction_never_reverses_velocity():
    cfg = deterministic_cfg(mu_table=0.9)
    eng = PhysicsEngine(cfg, 1e6, EDGE)
    p = DieParams.nominal(cfg, EDGE)
    st = DieState.at((0.0, 0.0))
    st.vel[:] = (5.0, 0.0)
    eng.step(st, p, np.zeros(2), np.zeros(2), 0.01)
    assert st.vel[0, 0] >= 0.0


def test_die_stays_inside_moving_glass():
    cfg = PhysicsConfig()
    eng = PhysicsEngine(cfg, R, EDGE)
    rng = np.random.default_rng(0)
    n = 200
    p = DieParams.sample(cfg, EDGE, n, rng)
    st = DieState.at((0.0, 0.0), n)
    dt = 0.001
    for k in range(2000):
        t = k * dt
        g = np.array([60 * np.sin(2 * np.pi * 3 * t), 40 * np.sin(2 * np.pi * 2 * t)])
        gv = np.array([60 * 2 * np.pi * 3 * np.cos(2 * np.pi * 3 * t), 40 * 2 * np.pi * 2 * np.cos(2 * np.pi * 2 * t)])
        eng.step(st, p, g, gv, dt, rng)
        d = np.linalg.norm(st.pos - g, axis=1)
        assert np.all(d <= R - p.radius + 1e-6)


def test_wall_collision_restitution():
    cfg = deterministic_cfg(mu_table=0.0, mu_wall=0.0)
    eng = PhysicsEngine(cfg, R, EDGE)
    p = DieParams.nominal(cfg, EDGE)
    p.restitution[:] = 0.5
    st = DieState.at((0.0, 0.0))
    st.vel[:] = (500.0, 0.0)
    hit_speed = None
    for _ in range(2000):
        info = eng.step(st, p, np.zeros(2), np.zeros(2), 0.0002)
        if info.hit[0]:
            hit_speed = info.normal_speed[0]
            break
    assert hit_speed == pytest.approx(500.0, rel=1e-6)
    assert st.vel[0, 0] == pytest.approx(-250.0, rel=1e-6)          # v' = -e v


def test_glass_push_transfers_momentum():
    """A resting die is accelerated by the approaching wall to the glass speed."""
    cfg = deterministic_cfg(mu_table=0.3)
    eng = PhysicsEngine(cfg, R, EDGE)
    p = DieParams.nominal(cfg, EDGE)
    p.restitution[:] = 0.0
    st = DieState.at((-(R - p.radius[0]) + 0.01, 0.0))   # touching the left wall
    gv = np.array([300.0, 0.0])
    g = np.zeros(2)
    dt = 0.0005
    for _ in range(200):
        g = g + gv * dt
        eng.step(st, p, g, gv, dt)
    # die is pushed along by the left wall and moves with the glass
    assert st.vel[0, 0] == pytest.approx(300.0, abs=15.0)
    assert np.linalg.norm(st.pos[0] - g) == pytest.approx(R - p.radius[0], abs=0.5)


def test_tangential_impulse_creates_spin():
    cfg = deterministic_cfg(mu_table=0.0, mu_wall=0.5)
    eng = PhysicsEngine(cfg, R, EDGE)
    p = DieParams.nominal(cfg, EDGE)
    st = DieState.at((0.0, -15.0))      # off-centre start -> oblique impact
    st.vel[:] = (500.0, 0.0)
    for _ in range(3000):
        info = eng.step(st, p, np.zeros(2), np.zeros(2), 0.0002)
        if info.hit[0]:
            break
    assert abs(st.omega[0]) > 1.0


def test_rollout_reaches_rest_and_follows_glass():
    cfg = PhysicsConfig()
    eng = PhysicsEngine(cfg, R, EDGE)
    rng = np.random.default_rng(1)
    n = 100
    p = DieParams.sample(cfg, EDGE, n, rng)
    st = DieState.at((0.0, 0.0), n)
    final, t, traj = eng.rollout_to_rest(st, p, np.zeros(2), np.array([600.0, 0.0]), np.full(n, 2500.0),
                                         max_time=3.0, dt=0.002, rng=rng, record_idx=np.arange(5))
    assert t < 3.0
    assert not np.any(final.vel)
    glass_stop = 600.0 ** 2 / (2 * 2500.0)
    d = np.linalg.norm(final.pos - np.array([glass_stop, 0.0]), axis=1)
    assert np.all(d <= R - p.radius + 1e-6)
    assert len(traj) >= 2 and traj[0].shape == (5, 2)
