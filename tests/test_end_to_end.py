"""End-to-end test on simulated die movements (rendering -> vision -> audio -> physics -> prediction)."""
import numpy as np

from dicetrack.config import AppConfig
from dicetrack.simulation.benchmark import run_scenario
from dicetrack.simulation.scenario import ScenarioSpec


def test_prediction_beats_naive_baseline_on_simulated_scenarios():
    cfg = AppConfig()
    spec = ScenarioSpec(duration_s=4.0, n_moves=3)
    results = [run_scenario(cfg, seed, use_audio=True, spec=spec, fps=60) for seed in (102, 104, 108)]
    errs = np.array([r.err_final for r in results])
    base = np.array([r.baseline for r in results])
    assert np.median(errs) < 8.0, errs
    assert errs.mean() < base.mean(), (errs, base)
    for r in results:
        assert 0.0 <= r.confidence <= 1.0
