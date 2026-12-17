"""Processing pipeline: vision + audio + physics prediction (no UI code).

``TrackingPipeline.process(frame)`` performs for every camera frame:

1. rectification of the frame onto the calibrated table plane
2. glass detection + Kalman / optical-flow tracking (position, velocity, acceleration)
3. die detection (if visible)
4. audio DSP of all samples recorded up to the frame time
5. particle filter: physics propagation, vision update, audio update
6. (asynchronous or synchronous) Monte-Carlo prediction of the final resting position

The result is a :class:`PipelineResult` which the UI (or tests) can consume.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional

import cv2
import numpy as np

from .audio.analyzer import AudioAnalyzer, AudioEvent
from .calibration import SurfaceCalibration
from .config import AppConfig
from .prediction import FinalPositionPredictor, ParticleFilter, Prediction, PredictionWorker
from .timebase import FpsCounter, Smoother, now
from .vision.camera import Frame
from .vision.dice_detector import DiceDetection, DiceDetector
from .vision.glass_tracker import GlassObservation, GlassTracker


@dataclass
class PipelineResult:
    frame: Frame
    rect: np.ndarray
    glass: GlassObservation
    die: Optional[DiceDetection]
    die_status: str                                 # "free", "visible", "hidden", "unknown"
    estimate: Optional[np.ndarray]                  # current filtered die position (mm)
    estimate_cov: Optional[np.ndarray]
    particles: Optional[np.ndarray]                 # (n, 2) subset for display
    particle_weights: Optional[np.ndarray]
    prediction: Optional[Prediction]
    audio_events: List[AudioEvent] = field(default_factory=list)
    audio_level_dbfs: float = -120.0
    sliding_level: float = 0.0
    audio_bands: Optional[np.ndarray] = None
    ess: float = 0.0
    process_ms: float = 0.0
    latency_ms: float = 0.0
    fps: float = 0.0
    extra: dict = field(default_factory=dict)


class TrackingPipeline:
    def __init__(self, cfg: AppConfig, calib: SurfaceCalibration, audio_source: Any = None,
                 synchronous_prediction: bool = False, seed: Optional[int] = None):
        self.cfg = cfg
        self.calib = calib
        seed = cfg.random_seed if seed is None else seed
        self.rng = np.random.default_rng(seed)
        self.glass = GlassTracker(cfg.glass, calib.px_per_mm)
        self.dice = DiceDetector(cfg.dice, calib.px_per_mm)
        self.dice.set_background(calib.background)
        self.pf = ParticleFilter(cfg, self.rng)
        self.predictor = FinalPositionPredictor(cfg, None if seed is None else seed + 1)
        self.sync = synchronous_prediction
        self.worker = None if synchronous_prediction else PredictionWorker(self.predictor, cfg.prediction.rollout_rate_hz)
        self.audio_source = audio_source
        sr = getattr(audio_source, "sample_rate", cfg.audio.sample_rate)
        self.analyzer = AudioAnalyzer(cfg.audio, sr) if audio_source is not None else None
        a = cfg.audio
        # audio events are final only after the analysis window + decay measurement
        self.audio_delay = (a.fft_size + (AudioAnalyzer.DECAY_HOPS + 2) * a.hop_size) / sr + 0.02 \
            if audio_source is not None else 0.0
        self.prev_glass: Optional[np.ndarray] = None
        self.prev_t: Optional[float] = None
        self.last_die_free: Optional[np.ndarray] = None
        self.prediction: Optional[Prediction] = None
        self._last_sync_pred_t = -1e9
        self.fps = FpsCounter()
        self.proc = Smoother(0.1)
        self.lat = Smoother(0.1)

    # ------------------------------------------------------------- control
    def reset(self) -> None:
        self.glass.reset()
        self.pf = ParticleFilter(self.cfg, self.rng)
        self.prev_glass = None
        self.prev_t = None
        self.last_die_free = None
        self.prediction = None
        if self.worker is not None:
            self.worker.result = None

    def set_die_position(self, pos_mm: np.ndarray) -> None:
        """Manual initialisation (e.g. mouse click in the board view)."""
        gc = self.prev_glass
        self.pf.initialize_at(pos_mm, self.cfg.prediction.init_position_std_mm, gc)
        self.last_die_free = np.asarray(pos_mm, float)

    def set_background(self, bg: np.ndarray) -> None:
        self.calib.background = bg
        self.dice.set_background(bg)

    def close(self) -> None:
        if self.worker is not None:
            self.worker.stop()

    # ------------------------------------------------------------- process
    def _process_audio(self, t_frame: float) -> List[AudioEvent]:
        if self.analyzer is None:
            return []
        new: List[AudioEvent] = []
        for samples, t_first in self.audio_source.drain():
            new.extend(self.analyzer.feed(samples, t_first))
        return new

    def process(self, frame: Frame) -> PipelineResult:
        t_start = now()
        t = frame.t
        rect = self.calib.warp(frame.image)
        gray = cv2.cvtColor(rect, cv2.COLOR_BGR2GRAY)
        obs = self.glass.update(rect, t, gray)
        gc = obs.center_mm if obs.tracking else None
        det = self.dice.detect(rect, gc, self.cfg.glass.inner_radius_mm, self.cfg.glass.outer_radius_mm)
        new_events = self._process_audio(t)

        R = self.cfg.glass.inner_radius_mm
        die_status = "unknown"
        if gc is None:
            # no glass: the die lies freely on the table
            if det is not None:
                self.last_die_free = det.center_mm
                die_status = "free"
            self.pf.state = None
            self.prev_glass, self.prev_t = None, None
            self.prediction = None
        else:
            inside = det is not None and np.linalg.norm(det.center_mm - gc) < R
            if det is not None and not inside and np.linalg.norm(det.center_mm - gc) > R + self.cfg.dice.edge_mm:
                # die visible outside of the glass -> not trapped
                self.last_die_free = det.center_mm
                die_status = "free"
                self.pf.state = None
            else:
                if self.prev_glass is not None and self.prev_t is not None and \
                        np.linalg.norm(gc - self.prev_glass) > max(R, 3000.0 * (t - self.prev_t)):
                    # physically impossible jump (glass lifted and put down elsewhere,
                    # tracker re-acquisition) -> start a new hypothesis set
                    self.pf.state = None
                    self.prev_glass = None
                if not self.pf.initialized:
                    if inside:
                        self.pf.initialize_at(det.center_mm, self.cfg.dice.measurement_noise_mm, gc)
                    elif self.last_die_free is not None and np.linalg.norm(self.last_die_free - gc) < R + 4:
                        self.pf.initialize_at(self.last_die_free, self.cfg.prediction.init_position_std_mm, gc)
                    else:
                        self.pf.initialize_uniform(gc)
                    self.pf.audio_eval_t = t - self.audio_delay
                elif self.prev_glass is not None and self.prev_t is not None:
                    self.pf.propagate(self.prev_glass, gc, self.prev_t, t)
                if inside:
                    self.pf.update_die_measurement(det.center_mm, self.cfg.dice.measurement_noise_mm)
                    die_status = "visible"
                else:
                    die_status = "hidden"
                if self.analyzer is not None:
                    self.pf.apply_audio_evidence(self.analyzer.events, t - self.audio_delay)
                self._predict(gc, obs.velocity_mm_s, t)
            self.prev_glass, self.prev_t = gc.copy(), t

        if self.worker is not None and self.pf.initialized:
            self.prediction = self.worker.result

        # ---- assemble result
        est = cov = parts = pw = None
        if self.pf.initialized:
            est, cov = self.pf.mean(), self.pf.covariance()
            k = min(150, self.pf.n)
            parts = self.pf.state.pos[:k].copy()
            pw = self.pf.weights[:k].copy()
        elif die_status == "free":
            est = self.last_die_free
        proc_ms = (now() - t_start) * 1000.0
        res = PipelineResult(
            frame=frame, rect=rect, glass=obs, die=det, die_status=die_status, estimate=est,
            estimate_cov=cov, particles=parts, particle_weights=pw, prediction=self.prediction,
            audio_events=new_events,
            audio_level_dbfs=self.analyzer.level_dbfs if self.analyzer else -120.0,
            sliding_level=self.analyzer.sliding_level if self.analyzer else 0.0,
            audio_bands=self.analyzer.band_levels() if self.analyzer else None,
            ess=self.pf.effective_sample_size() if self.pf.initialized else 0.0,
            process_ms=self.proc.update(proc_ms),
            latency_ms=self.lat.update(self._latency_ms(frame, proc_ms)),
            fps=self.fps.tick(),
        )
        return res

    @staticmethod
    def _latency_ms(frame: Frame, proc_ms: float) -> float:
        """Capture-to-result latency; falls back to the processing time for sources
        that do not use the wall clock (offline simulation)."""
        lat = now() - frame.t
        return lat * 1000.0 if 0.0 <= lat < 5.0 else proc_ms

    def _predict(self, gc: np.ndarray, gv: np.ndarray, t: float) -> None:
        st, pr, w = self.pf.state, self.pf.params, self.pf.weights
        if self.sync:
            if t - self._last_sync_pred_t >= 1.0 / self.cfg.prediction.rollout_rate_hz:
                self.prediction = self.predictor.predict(st, pr, w, gc, gv, t)
                self._last_sync_pred_t = t
        else:
            self.worker.submit(st, pr, w, gc, gv, t)

    def predict_now(self) -> Optional[Prediction]:
        """Synchronous prediction from the current filter state (used at the end of tests)."""
        if not self.pf.initialized or self.prev_glass is None:
            return None
        gv = self.glass.kf.vel if self.glass.kf.initialized else np.zeros(2)
        self.prediction = self.predictor.predict(self.pf.state, self.pf.params, self.pf.weights,
                                                 self.prev_glass, gv, self.prev_t or 0.0)
        return self.prediction
