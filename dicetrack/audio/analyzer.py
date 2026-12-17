"""Classical DSP analysis of the microphone signal.

Processing chain (per hop of ``hop_size`` samples, window ``fft_size``):

1. Hann window + real FFT -> magnitude spectrum ``|X_k|``.
2. **Spectral flux** ``SF = sum_k max(0, log(1+|X_k|) - log(1+|X_k^prev|))`` as
   onset detection function (sensitive to broadband transients such as
   impacts).
3. **Adaptive threshold**: ``SF > onset_threshold * median(SF_recent) + delta``
   together with a local-maximum check (peak picking) and a minimum
   inter-onset interval.
4. **Features** of every transient: peak level (dBFS), spectral centroid,
   high-frequency energy ratio (> 4 kHz), low-frequency ratio (< 500 Hz), crest
   factor and the energy decay rate measured over the following hops.
5. **Rule-based classification** (frequency & amplitude, no learning):

   * ``glass_impact`` - bright (high centroid, large HF share), ringing decay
     -> the die hits the glass wall.
   * ``table_impact`` - mid-frequency click -> the die tumbles on the table.
   * ``thump``        - low frequency (glass put down, hand knock).

6. **Sliding noise** (the glass rim rubbing on the table) is detected as a
   sustained level above the adaptive noise floor with a low crest factor.

All event times are expressed on the shared monotonic clock so that they can be
matched with video frames and simulated collisions.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Deque, List, Optional, Tuple

import numpy as np

from ..config import AudioConfig


@dataclass
class AudioEvent:
    t: float                     # event time (shared clock)
    kind: str                    # glass_impact | table_impact | thump
    peak_dbfs: float
    centroid_hz: float
    hf_ratio: float
    lf_ratio: float
    crest: float
    decay_db_s: float = 0.0
    strength: float = 0.0        # 0..1 relative loudness above noise floor


@dataclass
class _PendingOnset:
    t: float
    hop_index: int
    peak_dbfs: float
    centroid: float
    hf: float
    lf: float
    crest: float
    rms_db: float
    post_rms: List[float] = field(default_factory=list)


def _db(x: float) -> float:
    return 20.0 * np.log10(max(x, 1e-12))


class AudioAnalyzer:
    DECAY_HOPS = 6

    def __init__(self, cfg: AudioConfig, sample_rate: Optional[int] = None):
        self.cfg = cfg
        self.sr = int(sample_rate or cfg.sample_rate)
        self.n = cfg.fft_size
        self.hop = cfg.hop_size
        self.window = np.hanning(self.n).astype(np.float32)
        self.freqs = np.fft.rfftfreq(self.n, 1.0 / self.sr)
        self._hf_mask = self.freqs >= 4000.0
        self._lf_mask = self.freqs < 500.0
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_t0: Optional[float] = None       # time of buf[0]
        self.prev_logmag: Optional[np.ndarray] = None
        self.flux_hist: Deque[float] = deque(maxlen=max(8, int(0.5 * self.sr / self.hop)))
        self.flux_recent: Deque[float] = deque(maxlen=3)
        self.hop_count = 0
        self.last_onset_t = -1e9
        self.noise_floor_db = -70.0
        self.level_dbfs = -120.0
        self.sliding_level = 0.0
        self._slide_hops = 0
        self.spectrum = np.zeros(len(self.freqs))
        self.pending: List[_PendingOnset] = []
        self.events: List[AudioEvent] = []
        self._candidate: Optional[Tuple[float, int, np.ndarray, np.ndarray]] = None
        self._candidate_t = 0.0

    # ------------------------------------------------------------------ IO
    def feed(self, samples: np.ndarray, t_first: float) -> List[AudioEvent]:
        """Add mono float samples (``-1..1``) whose first sample was recorded at
        ``t_first`` (shared clock).  Returns newly classified events."""
        samples = np.asarray(samples, dtype=np.float32).ravel()
        if self.buf_t0 is None or len(self.buf) == 0:
            self.buf_t0 = t_first - len(self.buf) / self.sr
        self.buf = np.concatenate([self.buf, samples])
        new: List[AudioEvent] = []
        while len(self.buf) >= self.n:
            frame = self.buf[: self.n]
            t_frame = self.buf_t0
            new.extend(self._process_frame(frame, t_frame))
            self.buf = self.buf[self.hop:]
            self.buf_t0 += self.hop / self.sr
        self.events.extend(new)
        if len(self.events) > 500:
            self.events = self.events[-500:]
        return new

    # -------------------------------------------------------------- frames
    def _process_frame(self, frame: np.ndarray, t_frame: float) -> List[AudioEvent]:
        cfg = self.cfg
        out: List[AudioEvent] = []
        self.hop_count += 1
        rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)) + 1e-12)
        peak = float(np.max(np.abs(frame)) + 1e-12)
        rms_db = _db(rms)
        self.level_dbfs = rms_db
        mag = np.abs(np.fft.rfft(frame * self.window))
        self.spectrum = mag
        logmag = np.log1p(mag * 10.0)
        flux = 0.0 if self.prev_logmag is None else float(np.sum(np.maximum(logmag - self.prev_logmag, 0.0)))
        self.prev_logmag = logmag

        # adaptive noise floor (slow rise, fast fall)
        if rms_db < self.noise_floor_db:
            self.noise_floor_db = 0.7 * self.noise_floor_db + 0.3 * rms_db
        else:
            self.noise_floor_db += 0.02 * (rms_db - self.noise_floor_db)

        # finish pending onsets (decay measurement)
        still: List[_PendingOnset] = []
        for p in self.pending:
            p.post_rms.append(rms_db)
            if len(p.post_rms) >= self.DECAY_HOPS:
                out.append(self._classify(p))
            else:
                still.append(p)
        self.pending = still

        # peak picking on the flux: the candidate from the previous hop is an
        # onset if it is a local maximum above the adaptive threshold.
        med = float(np.median(self.flux_hist)) if self.flux_hist else flux
        thresh = cfg.onset_threshold * med + 2.0
        if self._candidate is not None:
            c_flux, c_hop, c_frame, c_mag = self._candidate
            c_t = self._candidate_t
            if flux <= c_flux:
                self._emit_onset(c_t, c_hop, c_frame, c_mag)
            self._candidate = None
        prev_flux = self.flux_recent[-1] if self.flux_recent else 0.0
        if flux > thresh and flux >= prev_flux and (t_frame - self.last_onset_t) > cfg.min_onset_interval_s:
            peak_db = _db(peak)
            if peak_db > cfg.min_peak_dbfs:
                self._candidate = (flux, self.hop_count, frame.copy(), mag)
                # time of the transient = position of the envelope maximum in the new part
                env_idx = int(np.argmax(np.abs(frame)))
                self._candidate_t = t_frame + env_idx / self.sr + cfg.latency_offset_s
        self.flux_hist.append(flux)
        self.flux_recent.append(flux)

        # sliding noise: sustained energy with low crest factor
        crest = peak / rms
        if rms_db > self.noise_floor_db + 8.0 and crest < cfg.slide_crest_max:
            self._slide_hops += 1
        else:
            self._slide_hops = max(0, self._slide_hops - 2)
        sustained = self._slide_hops * self.hop / self.sr > 0.08
        target = np.clip((rms_db - self.noise_floor_db) / 30.0, 0.0, 1.0) if sustained else 0.0
        self.sliding_level += 0.3 * (target - self.sliding_level)
        return out

    def _emit_onset(self, t: float, hop: int, frame: np.ndarray, mag: np.ndarray) -> None:
        power = mag ** 2
        total = float(np.sum(power)) + 1e-12
        centroid = float(np.sum(self.freqs * power) / total)
        hf = float(np.sum(power[self._hf_mask]) / total)
        lf = float(np.sum(power[self._lf_mask]) / total)
        rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)) + 1e-12)
        peak = float(np.max(np.abs(frame)) + 1e-12)
        self.pending.append(_PendingOnset(t, hop, _db(peak), centroid, hf, lf, peak / rms, _db(rms)))
        self.last_onset_t = t

    def _classify(self, p: _PendingOnset) -> AudioEvent:
        cfg = self.cfg
        # energy decay rate from the RMS envelope after the onset (linear fit)
        y = np.array([p.rms_db] + p.post_rms)
        x = np.arange(len(y)) * self.hop / self.sr
        slope = float(np.polyfit(x, y, 1)[0]) if len(y) > 2 else 0.0
        decay = -slope
        if p.centroid >= cfg.glass_centroid_hz and p.hf >= cfg.glass_hf_ratio:
            kind = "glass_impact"
        elif p.centroid >= cfg.table_centroid_hz:
            kind = "table_impact"
        else:
            kind = "thump"
        strength = float(np.clip((p.peak_dbfs - self.noise_floor_db) / 50.0, 0.0, 1.0))
        return AudioEvent(p.t, kind, p.peak_dbfs, p.centroid, p.hf, p.lf, p.crest, decay, strength)

    # ------------------------------------------------------------ queries
    def events_between(self, t0: float, t1: float, kinds: Tuple[str, ...] = ("glass_impact",)) -> List[AudioEvent]:
        return [e for e in self.events if t0 <= e.t <= t1 and e.kind in kinds]

    def band_levels(self, n_bands: int = 24) -> np.ndarray:
        """Log-spaced band levels of the latest spectrum (for display), in dB."""
        edges = np.geomspace(60, self.sr / 2, n_bands + 1)
        out = np.zeros(n_bands)
        for i in range(n_bands):
            m = (self.freqs >= edges[i]) & (self.freqs < edges[i + 1])
            out[i] = _db(float(np.sqrt(np.mean(self.spectrum[m] ** 2))) / self.n) if np.any(m) else -120.0
        return out
