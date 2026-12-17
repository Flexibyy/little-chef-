"""Tests of the DSP chain: transient detection, timing and classification."""
import numpy as np
import pytest

from dicetrack.audio import AudioAnalyzer
from dicetrack.config import AudioConfig

SR = 44100


def make_signal(duration, events, seed=0):
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 10 ** (-62 / 20), int(duration * SR))
    tt = np.arange(int(0.08 * SR)) / SR
    for t0, kind in events:
        if kind == "glass":
            s = 0.3 * (np.sin(2 * np.pi * 4300 * tt) + 0.7 * np.sin(2 * np.pi * 6650 * tt) +
                       0.5 * np.sin(2 * np.pi * 8900 * tt)) * np.exp(-tt / 0.012)
            s += 0.2 * rng.normal(0, 1, len(tt)) * np.exp(-tt / 0.0015)
        else:   # low thump
            s = 0.5 * np.sin(2 * np.pi * 120 * tt) * np.exp(-tt / 0.02)
        i = int(t0 * SR)
        x[i:i + len(s)] += s[: len(x) - i]
    return x.astype(np.float32)


def run(x, t_offset=100.0, block=256):
    an = AudioAnalyzer(AudioConfig(), SR)
    ev = []
    for i in range(0, len(x) - block + 1, block):
        ev += an.feed(x[i:i + block], t_offset + i / SR)
    return an, ev


def test_silence_produces_no_events():
    _, ev = run(make_signal(1.0, []))
    assert ev == []


def test_glass_impacts_detected_with_correct_time_and_class():
    times = [0.3, 0.7, 1.15]
    _, ev = run(make_signal(1.6, [(t, "glass") for t in times]))
    assert len(ev) == 3
    for e, t in zip(ev, times):
        assert e.kind == "glass_impact"
        assert e.t - 100.0 == pytest.approx(t, abs=0.006)      # within 6 ms of the true onset
        assert e.centroid_hz > 3000


def test_low_frequency_thump_is_not_a_glass_impact():
    _, ev = run(make_signal(1.0, [(0.4, "thump")]))
    assert len(ev) == 1
    assert ev[0].kind == "thump"


def test_band_levels_shape():
    an, _ = run(make_signal(0.5, [(0.2, "glass")]))
    assert an.band_levels(16).shape == (16,)
