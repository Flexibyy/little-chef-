"""Tests of the particle filter, audio evidence and Monte-Carlo summary."""
import numpy as np
import pytest

from dicetrack.audio.analyzer import AudioEvent
from dicetrack.config import AppConfig
from dicetrack.prediction import FinalPositionPredictor, ParticleFilter, summarize, systematic_resample


def test_systematic_resample_counts():
    rng = np.random.default_rng(0)
    w = np.array([0.7, 0.2, 0.1, 0.0])
    idx = systematic_resample(w, 1000, rng)
    counts = np.bincount(idx, minlength=4)
    assert counts[3] == 0
    assert counts[0] == pytest.approx(700, abs=2)


def test_summary_of_cluster():
    rng = np.random.default_rng(1)
    pts = rng.normal([100, 50], 2.0, (500, 2))
    s = summarize(pts, 2.0, 8.0)
    assert np.linalg.norm(s["mode"] - [100, 50]) < 2.0
    assert s["confidence"] > 0.95
    assert s["r90"] < 6


def test_vision_update_concentrates_particles():
    cfg = AppConfig(random_seed=0)
    pf = ParticleFilter(cfg)
    pf.initialize_uniform(np.array([100.0, 100.0]))
    pf.update_die_measurement(np.array([110.0, 95.0]), 2.0)
    assert np.linalg.norm(pf.mean() - [110, 95]) < 3.0


def test_audio_evidence_prefers_particles_with_matching_collision():
    cfg = AppConfig(random_seed=0)
    pf = ParticleFilter(cfg)
    pf.initialize_at([0.0, 0.0], 1.0)
    n = pf.n
    half = n // 2
    pf.impact_t[:half, 0] = 1.000      # first half: collision at the audio event time
    pf.impact_v[:half, 0] = 500.0
    pf.audio_eval_t = 0.9
    pf.apply_audio_evidence([AudioEvent(1.005, "glass_impact", -20, 5000, 0.5, 0.0, 8.0)], 1.2)
    if pf.last_resampled:
        assert np.mean(pf.impact_t[:, 0] == 1.0) > 0.6
    else:
        assert pf.weights[:half].sum() > 0.6


def test_predictor_glass_at_rest_returns_current_positions():
    cfg = AppConfig(random_seed=0)
    pf = ParticleFilter(cfg)
    pf.initialize_at([50.0, 60.0], 1.0, glass_center=np.array([50.0, 60.0]))
    pred = FinalPositionPredictor(cfg, seed=0).predict(pf.state, pf.params, pf.weights,
                                                      np.array([50.0, 60.0]), np.zeros(2), 0.0)
    assert np.linalg.norm(pred.mode - [50, 60]) < 2.0
    assert pred.confidence > 0.9
