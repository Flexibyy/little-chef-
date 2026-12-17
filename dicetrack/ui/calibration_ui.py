"""Interactive calibration of the play surface.

Step 1 - corners: the four corners of the rectangular play area are proposed
automatically (largest quadrilateral).  Press ``A`` to accept the proposal or
click the four corners manually (any order) and press ``ENTER``.
Step 2 - background: remove glass and die from the surface and press ``B``
(median of 15 frames is stored as reference for die detection) or ``S`` to skip.
``R`` restarts the clicks, ``ESC`` cancels.
"""
from __future__ import annotations

from typing import List, Optional

import cv2
import numpy as np

from ..calibration import SurfaceCalibration, capture_background, detect_surface_corners
from ..config import AppConfig
from ..vision.camera import FrameSource
from .drawing import put_text


def run_calibration(source: FrameSource, cfg: AppConfig, window: str) -> Optional[SurfaceCalibration]:
    clicks: List[List[float]] = []
    state = {"scale": 1.0}

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN and len(clicks) < 4:
            s = state["scale"]
            clicks.append([x / s, y / s])

    cv2.namedWindow(window, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(window, on_mouse)
    calib: Optional[SurfaceCalibration] = None
    auto = None
    n = 0
    while calib is None:
        f = source.read()
        if f is None:
            continue
        frame = f.image
        if n % 10 == 0:
            auto = detect_surface_corners(frame)
        n += 1
        vis = frame.copy()
        if auto is not None and not clicks:
            cv2.polylines(vis, [auto.astype(np.int32)], True, (0, 255, 255), 2, cv2.LINE_AA)
        for i, c in enumerate(clicks):
            cv2.circle(vis, (int(c[0]), int(c[1])), 6, (0, 0, 255), 2)
            put_text(vis, str(i + 1), (c[0] + 8, c[1] - 8), 0.6, (0, 0, 255))
        if len(clicks) == 4:
            cv2.polylines(vis, [np.array(clicks, np.int32)], True, (0, 0, 255), 2, cv2.LINE_AA)
        lines = ["KALIBRIERUNG 1/2: Ecken der Spielflaeche",
                 f"Groesse: {cfg.surface.width_mm:.0f} x {cfg.surface.height_mm:.0f} mm (config surface.*)",
                 "A = automatische Ecken uebernehmen | 4x klicken + ENTER | R = neu | ESC = Abbruch"]
        for i, t in enumerate(lines):
            put_text(vis, t, (10, 25 + 24 * i), 0.55, (0, 255, 255), box=True)
        maxw = 1280
        state["scale"] = min(1.0, maxw / vis.shape[1])
        if state["scale"] < 1.0:
            vis = cv2.resize(vis, None, fx=state["scale"], fy=state["scale"])
        cv2.imshow(window, vis)
        k = cv2.waitKey(1) & 0xFF
        if k == 27:
            return None
        if k in (ord("r"), ord("R")):
            clicks.clear()
        if k in (ord("a"), ord("A")) and auto is not None:
            calib = SurfaceCalibration(auto, cfg.surface.width_mm, cfg.surface.height_mm, cfg.surface.px_per_mm,
                                       (frame.shape[1], frame.shape[0]))
        if k in (13, 10) and len(clicks) == 4:
            calib = SurfaceCalibration(np.array(clicks, np.float32), cfg.surface.width_mm, cfg.surface.height_mm,
                                       cfg.surface.px_per_mm, (frame.shape[1], frame.shape[0]))

    # ---- step 2: background
    while True:
        f = source.read()
        if f is None:
            continue
        vis = calib.warp(f.image)
        put_text(vis, "KALIBRIERUNG 2/2: Glas und Wuerfel entfernen", (10, 25), 0.55, (0, 255, 255), box=True)
        put_text(vis, "B = Hintergrund aufnehmen | S = ueberspringen", (10, 47), 0.55, (0, 255, 255), box=True)
        put_text(vis, f"Reprojektionsfehler: {calib.reprojection_error():.2f} px", (10, 69), 0.55, (0, 255, 255), box=True)
        cv2.imshow(window, vis)
        k = cv2.waitKey(1) & 0xFF
        if k == 27:
            return None
        if k in (ord("s"), ord("S")):
            break
        if k in (ord("b"), ord("B")):
            frames = []
            while len(frames) < 15:
                g = source.read()
                if g is not None:
                    frames.append(g.image)
            calib.background = capture_background(frames, calib)
            break
    cv2.setMouseCallback(window, lambda *a: None)
    return calib


def auto_calibrate(source, cfg: AppConfig, empty_frames: List[np.ndarray]) -> Optional[SurfaceCalibration]:
    """Non-interactive calibration from frames of the empty surface."""
    corners = detect_surface_corners(empty_frames[0])
    if corners is None:
        return None
    h, w = empty_frames[0].shape[:2]
    calib = SurfaceCalibration(corners, cfg.surface.width_mm, cfg.surface.height_mm, cfg.surface.px_per_mm, (w, h))
    calib.background = capture_background(empty_frames, calib)
    return calib
