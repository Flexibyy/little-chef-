"""Main application loop with OpenCV GUI (and a headless variant)."""
from __future__ import annotations

import time
from collections import deque
from typing import Any, Deque, Optional, Tuple

import cv2
import numpy as np

from ..calibration import SurfaceCalibration
from ..config import AppConfig
from ..pipeline import PipelineResult, TrackingPipeline
from ..timebase import now
from ..vision.camera import FrameSource
from .calibration_ui import run_calibration
from .drawing import BoardView, compose, draw_camera_panel, draw_status_bar

HELP = [
    "Tasten: Q/ESC Ende | C Kalibrieren | B Hintergrund | R Reset | D Wuerfel per Klick setzen",
    "        SPACE Pause | T Bahnen | P Partikel | F Flow | S Konfig speichern | H Hilfe",
]


class DiceApp:
    def __init__(self, cfg: AppConfig, source: FrameSource, calib: SurfaceCalibration, audio: Any = None,
                 config_path: Optional[str] = None, truth_source: Any = None):
        self.cfg = cfg
        self.source = source
        self.audio = audio
        self.calib = calib
        self.config_path = config_path
        self.truth_source = truth_source
        self.pipeline = TrackingPipeline(cfg, calib, audio)
        self.board = BoardView(cfg, calib, cfg.ui.board_height_px)
        self.window = cfg.ui.window_name
        self.show_traj = True
        self.show_particles = cfg.ui.show_particles
        self.show_flow = cfg.ui.show_flow
        self.show_help = True
        self.paused = False
        self.place_die = False
        self.recent_events: Deque[Tuple[str, float]] = deque(maxlen=6)
        self._cam_w = 0
        self._last: Optional[PipelineResult] = None
        self.message = ""
        self.message_t = 0.0

    # ----------------------------------------------------------------- mouse
    def _on_mouse(self, event, x, y, flags, param) -> None:
        if event != cv2.EVENT_LBUTTONDOWN or not self.place_die:
            return
        if x < self._cam_w or y >= self.board.h:
            return
        mm = self.board.to_mm((x - self._cam_w, y))
        self.pipeline.set_die_position(mm)
        self.place_die = False
        self._msg(f"Wuerfelposition gesetzt: ({mm[0]:.0f}, {mm[1]:.0f}) mm")

    def _msg(self, text: str) -> None:
        self.message, self.message_t = text, now()

    # --------------------------------------------------------------- render
    def render(self, res: PipelineResult) -> np.ndarray:
        truth = self.truth_source.ground_truth(res.frame.t) if self.truth_source is not None else None
        cam = draw_camera_panel(res, self.calib, self.cfg, self.show_flow)
        board = self.board.draw(res, self.show_particles, self.show_traj, truth)
        t = res.frame.t
        for e in res.audio_events:
            self.recent_events.append((e.kind, e.t))
        ev = [(k, max(0.0, t - te)) for k, te in self.recent_events if t - te < 3.0]
        extra = []
        if truth is not None and res.prediction is not None:
            err = np.linalg.norm(res.prediction.mode - truth["final"])
            extra.append(f"[Simulation] Fehler Vorhersage vs. Wahrheit: {err:5.1f} mm")
        if self.message and now() - self.message_t < 3.0:
            extra.append(self.message)
        if self.place_die:
            extra.append(">> Klick in die Spielflaeche setzt die Wuerfelposition")
        if self.show_help:
            extra.extend(HELP)
        out, self._cam_w, _ = compose(cam, board, lambda w: draw_status_bar(w, res, extra, ev,
                                                                           height=120 + 19 * max(0, len(extra) - 1)))
        return out

    # ----------------------------------------------------------------- keys
    def _handle_key(self, k: int) -> bool:
        if k in (27, ord("q"), ord("Q")):
            return False
        if k in (ord("h"), ord("H")):
            self.show_help = not self.show_help
        elif k == ord(" "):
            self.paused = not self.paused
        elif k in (ord("t"), ord("T")):
            self.show_traj = not self.show_traj
        elif k in (ord("p"), ord("P")):
            self.show_particles = not self.show_particles
        elif k in (ord("f"), ord("F")):
            self.show_flow = not self.show_flow
        elif k in (ord("r"), ord("R")):
            self.pipeline.reset()
            self._msg("Tracking zurueckgesetzt")
        elif k in (ord("d"), ord("D")):
            self.place_die = True
        elif k in (ord("s"), ord("S")) and self.config_path:
            self.cfg.save(self.config_path)
            self._msg(f"Konfiguration gespeichert: {self.config_path}")
        elif k in (ord("b"), ord("B")):
            frames = []
            while len(frames) < 15:
                f = self.source.read()
                if f is not None:
                    frames.append(self.calib.warp(f.image))
            bg = np.median(np.stack(frames), axis=0).astype(np.uint8)
            self.pipeline.set_background(bg)
            self.calib.save(self.cfg.calibration_file)
            self._msg("Hintergrund aufgenommen")
        elif k in (ord("c"), ord("C")):
            cal = run_calibration(self.source, self.cfg, self.window)
            if cal is not None:
                cal.save(self.cfg.calibration_file)
                self.pipeline.close()
                self.calib = cal
                self.pipeline = TrackingPipeline(self.cfg, cal, self.audio)
                self.board = BoardView(self.cfg, cal, self.cfg.ui.board_height_px)
                self._msg("Kalibrierung gespeichert")
            cv2.setMouseCallback(self.window, self._on_mouse)
        return True

    # ----------------------------------------------------------------- loop
    def run(self) -> None:
        cv2.namedWindow(self.window, cv2.WINDOW_NORMAL)
        cv2.setMouseCallback(self.window, self._on_mouse)
        try:
            while True:
                if not self.paused or self._last is None:
                    f = self.source.read()
                    if f is None:
                        if getattr(self.source, "finished", False):
                            break
                        continue
                    self._last = self.pipeline.process(f)
                img = self.render(self._last)
                cv2.imshow(self.window, img)
                k = cv2.waitKey(1) & 0xFF
                if k != 255 and not self._handle_key(k):
                    break
                if cv2.getWindowProperty(self.window, cv2.WND_PROP_VISIBLE) < 1:
                    break
        finally:
            self.pipeline.close()
            cv2.destroyAllWindows()


def run_headless(cfg: AppConfig, source: FrameSource, calib: SurfaceCalibration, audio: Any = None,
                 max_frames: int = 600, truth_source: Any = None, screenshot: Optional[str] = None,
                 synchronous: bool = True) -> dict:
    """Process frames without a window and print a summary (for servers / CI)."""
    pipe = TrackingPipeline(cfg, calib, audio, synchronous_prediction=synchronous)
    app = DiceApp.__new__(DiceApp)   # reuse the rendering code for screenshots
    app.cfg, app.calib, app.truth_source = cfg, calib, truth_source
    app.board = BoardView(cfg, calib, cfg.ui.board_height_px)
    app.show_flow = app.show_particles = app.show_traj = True
    app.show_help, app.place_die, app.message, app.message_t = False, False, "", 0.0
    app.recent_events = deque(maxlen=6)
    stats = {"frames": 0, "process_ms": [], "glass_detected": 0, "audio_events": 0, "errors": []}
    res = None
    t0 = time.perf_counter()
    try:
        while stats["frames"] < max_frames:
            f = source.read()
            if f is None:
                if getattr(source, "finished", False):
                    break
                continue
            res = pipe.process(f)
            stats["frames"] += 1
            stats["process_ms"].append(res.process_ms)
            stats["glass_detected"] += int(res.glass.detected)
            stats["audio_events"] += len(res.audio_events)
            if truth_source is not None and res.prediction is not None:
                gt = truth_source.ground_truth(f.t)
                if gt is not None:
                    stats["errors"].append(float(np.linalg.norm(res.prediction.mode - gt["final"])))
            if screenshot and res is not None and stats["frames"] % 30 == 0:
                cv2.imwrite(screenshot, app.render(res))
        if screenshot and res is not None:
            cv2.imwrite(screenshot, app.render(res))
    finally:
        pipe.close()
    wall = time.perf_counter() - t0
    pm = np.array(stats["process_ms"]) if stats["process_ms"] else np.zeros(1)
    summary = {
        "frames": stats["frames"],
        "wall_fps": stats["frames"] / max(wall, 1e-9),
        "process_ms_mean": float(pm.mean()),
        "process_ms_p95": float(np.percentile(pm, 95)),
        "glass_detection_rate": stats["glass_detected"] / max(stats["frames"], 1),
        "audio_events": stats["audio_events"],
        "final_error_mm": stats["errors"][-1] if stats["errors"] else None,
        "prediction": None if res is None or res.prediction is None else
        {"mode": res.prediction.mode.tolist(), "confidence": res.prediction.confidence, "r90": res.prediction.r90},
    }
    return summary
