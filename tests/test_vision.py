"""Tests of calibration, glass detection/tracking and die detection on rendered images."""
import numpy as np
import pytest

from dicetrack.calibration import SurfaceCalibration, capture_background, detect_surface_corners
from dicetrack.config import AppConfig
from dicetrack.simulation import SceneRenderer
from dicetrack.vision import ConstantAccelerationKF, DiceDetector, GlassTracker


@pytest.fixture(scope="module")
def setup():
    cfg = AppConfig()
    r = SceneRenderer(cfg, seed=3)
    empty = [r.render(None, None) for _ in range(3)]
    corners = detect_surface_corners(empty[0])
    cal = SurfaceCalibration(corners, cfg.surface.width_mm, cfg.surface.height_mm, cfg.surface.px_per_mm, r.size)
    cal.background = capture_background(empty, cal)
    return cfg, r, cal


def test_auto_corner_detection(setup):
    cfg, r, cal = setup
    err = np.linalg.norm(cal.image_corners - r.image_corners, axis=1)
    assert np.all(err < 3.0)


def test_homography_roundtrip(setup, tmp_path):
    _, _, cal = setup
    pts = np.array([[10.0, 20.0], [200.0, 150.0], [390.0, 290.0]])
    assert np.allclose(cal.img_to_mm(cal.mm_to_img(pts)), pts, atol=1e-6)
    f = tmp_path / "cal.json"
    cal.save(f)
    cal2 = SurfaceCalibration.load(f)
    assert np.allclose(cal2.H_img2mm, cal.H_img2mm)
    assert cal2.background is not None


def test_glass_detection_accuracy(setup):
    cfg, r, cal = setup
    tracker = GlassTracker(cfg.glass, cal.px_per_mm)
    for c in [(100.0, 80.0), (250.0, 200.0), (320.0, 120.0)]:
        tracker.reset()
        obs = tracker.update(cal.warp(r.render(np.array(c), None)), 0.0)
        assert obs.detected
        assert np.linalg.norm(obs.measured_center_mm - c) < 1.5


def test_glass_tracking_velocity(setup):
    cfg, r, cal = setup
    tracker = GlassTracker(cfg.glass, cal.px_per_mm)
    v = np.array([300.0, -120.0])
    p0 = np.array([120.0, 180.0])
    for k in range(40):
        t = k / 60.0
        obs = tracker.update(cal.warp(r.render(p0 + v * t, None)), t)
    assert np.linalg.norm(obs.velocity_mm_s - v) < 25.0
    assert np.linalg.norm(obs.center_mm - (p0 + v * t)) < 1.5


def test_die_detection(setup):
    cfg, r, cal = setup
    det = DiceDetector(cfg.dice, cal.px_per_mm)
    det.set_background(cal.background)
    glass = np.array([200.0, 150.0])
    die = np.array([210.0, 140.0])
    d = det.detect(cal.warp(r.render(glass, die, 0.4)), glass, cfg.glass.inner_radius_mm, cfg.glass.outer_radius_mm)
    assert d is not None
    assert np.linalg.norm(d.center_mm - die) < 1.5
    assert d.side_mm == pytest.approx(cfg.dice.edge_mm, rel=0.25)
    # hidden die -> nothing detected
    assert det.detect(cal.warp(r.render(glass, die, 0.4, die_visible=False)), glass,
                      cfg.glass.inner_radius_mm, cfg.glass.outer_radius_mm) is None


def test_kalman_constant_acceleration():
    kf = ConstantAccelerationKF(1e4)   # low jerk noise: constant acceleration
    kf.init(np.zeros(2))
    a = np.array([800.0, -300.0])
    rng = np.random.default_rng(0)
    for k in range(1, 120):
        t = k / 60
        kf.predict(1 / 60)
        kf.update_position(0.5 * a * t * t + rng.normal(0, 0.5, 2), 0.5)
    assert np.linalg.norm(kf.vel - a * t) < 20
    assert np.linalg.norm(kf.acc - a) < 150
