"""Detection and tracking of the upside-down transparent glass.

Detection (per frame, in the rectified top-down image):

* ``hough``  - the glass rim touching the table is a circle of known metric
  radius.  ``cv2.HoughCircles`` (gradient method) searches a narrow radius band
  around the calibrated rim radius inside a region of interest centred at the
  Kalman prediction.  Among the candidates the one with the smallest
  Mahalanobis distance to the prediction is chosen.
* ``marker`` - optional coloured sticker on the glass base.  HSV colour
  segmentation, morphological cleaning, largest contour, centroid from image
  moments.  (Note: the base is above the table plane; the marker should be
  centred and the camera roughly above the table to keep parallax small.)
* ``auto``   - marker if found, otherwise Hough.

Tracking: a constant-acceleration Kalman filter fuses the detected positions
with the median optical-flow velocity of rim features.  The filter output
(position, velocity, acceleration) drives the physics simulation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import cv2
import numpy as np

from ..config import GlassConfig
from .kalman import ConstantAccelerationKF
from .optical_flow import FlowResult, RimFlowEstimator


@dataclass
class GlassObservation:
    t: float
    detected: bool = False
    tracking: bool = False
    measured_center_mm: Optional[np.ndarray] = None
    radius_mm: float = 0.0
    center_mm: Optional[np.ndarray] = None      # filtered
    velocity_mm_s: np.ndarray = field(default_factory=lambda: np.zeros(2))
    accel_mm_s2: np.ndarray = field(default_factory=lambda: np.zeros(2))
    method: str = ""
    flow: Optional[FlowResult] = None
    candidates: List[Tuple[float, float, float]] = field(default_factory=list)

    @property
    def speed(self) -> float:
        return float(np.hypot(*self.velocity_mm_s))


class GlassTracker:
    def __init__(self, cfg: GlassConfig, px_per_mm: float):
        self.cfg = cfg
        self.ppm = px_per_mm
        self.kf = ConstantAccelerationKF(cfg.process_noise)
        self.flow = RimFlowEstimator(px_per_mm)
        self.last_t: Optional[float] = None
        self.lost_frames = 0
        self.rim_radius_mm = 0.5 * (cfg.inner_radius_mm + cfg.outer_radius_mm)
        self._force_reinit = False

    def reset(self) -> None:
        self.kf = ConstantAccelerationKF(self.cfg.process_noise)
        self.flow.reset()
        self.last_t = None
        self.lost_frames = 0

    # ------------------------------------------------------------ detection
    def _roi(self, shape: Tuple[int, int]) -> Tuple[int, int, int, int]:
        h, w = shape[:2]
        if not self.kf.initialized or self.lost_frames > self.cfg.max_lost_frames:
            return 0, 0, w, h
        c = self.kf.pos * self.ppm
        m = (self.cfg.outer_radius_mm + self.cfg.roi_margin_mm) * self.ppm
        x0, y0 = int(max(0, c[0] - m)), int(max(0, c[1] - m))
        x1, y1 = int(min(w, c[0] + m)), int(min(h, c[1] + m))
        if x1 - x0 < 10 or y1 - y0 < 10:
            return 0, 0, w, h
        return x0, y0, x1, y1

    def detect_hough(self, gray: np.ndarray) -> List[Tuple[float, float, float]]:
        x0, y0, x1, y1 = self._roi(gray.shape)
        roi = gray[y0:y1, x0:x1]
        roi = cv2.GaussianBlur(roi, (5, 5), 1.2)
        tol = self.cfg.radius_tolerance
        rmin = int(max(3, self.cfg.inner_radius_mm * (1 - tol) * self.ppm))
        rmax = int(self.cfg.outer_radius_mm * (1 + tol) * self.ppm + 1)
        circles = cv2.HoughCircles(roi, cv2.HOUGH_GRADIENT, dp=1.0, minDist=rmin,
                                   param1=self.cfg.hough_param1, param2=self.cfg.hough_param2,
                                   minRadius=rmin, maxRadius=rmax)
        out: List[Tuple[float, float, float]] = []
        if circles is not None:
            for cx, cy, r in circles[0][:8]:
                out.append(((cx + x0) / self.ppm, (cy + y0) / self.ppm, r / self.ppm))
        return out

    def detect_marker(self, bgr: np.ndarray) -> List[Tuple[float, float, float]]:
        x0, y0, x1, y1 = self._roi(bgr.shape)
        hsv = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, np.array(self.cfg.marker_hsv_low), np.array(self.cfg.marker_hsv_high))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return []
        c = max(contours, key=cv2.contourArea)
        area_mm2 = cv2.contourArea(c) / self.ppm ** 2
        dmin, dmax = self.cfg.marker_min_diameter_mm, self.cfg.marker_max_diameter_mm
        if not (np.pi / 4 * dmin ** 2 <= area_mm2 <= np.pi / 4 * dmax ** 2):
            return []
        M = cv2.moments(c)
        if M["m00"] <= 0:
            return []
        return [((M["m10"] / M["m00"] + x0) / self.ppm, (M["m01"] / M["m00"] + y0) / self.ppm, self.rim_radius_mm)]

    def _select(self, cands: List[Tuple[float, float, float]]) -> Optional[Tuple[float, float, float]]:
        if not cands:
            return None
        if not self.kf.initialized or self.lost_frames > self.cfg.max_lost_frames:
            # prefer radius closest to the calibrated rim radius
            return min(cands, key=lambda c: abs(c[2] - self.rim_radius_mm))
        std = self.cfg.measurement_noise_mm
        scored = [(self.kf.gate(np.array(c[:2]), std) + 0.5 * ((c[2] - self.rim_radius_mm) / 2.0) ** 2, c)
                  for c in cands]
        d2, best = min(scored, key=lambda s: s[0])
        if d2 > self.cfg.gate_chi2:         # outside validation gate
            # recovery: after a few missed frames accept the candidate whose radius
            # fits best (the filter will be re-initialised by the caller)
            if self.lost_frames >= 2:
                cand = min(cands, key=lambda c: abs(c[2] - self.rim_radius_mm))
                if abs(cand[2] - self.rim_radius_mm) < 0.1 * self.rim_radius_mm:
                    self._force_reinit = True
                    return cand
            return None
        return best

    # --------------------------------------------------------------- update
    def update(self, rect_bgr: np.ndarray, t: float, gray: Optional[np.ndarray] = None) -> GlassObservation:
        if gray is None:
            gray = cv2.cvtColor(rect_bgr, cv2.COLOR_BGR2GRAY)
        obs = GlassObservation(t=t)
        dt = 0.0 if self.last_t is None else max(t - self.last_t, 0.0)
        self.last_t = t
        if self.kf.initialized:
            self.kf.predict(dt)

        cands: List[Tuple[float, float, float]] = []
        method = self.cfg.detection_method
        if method in ("marker", "auto"):
            cands = self.detect_marker(rect_bgr)
            obs.method = "marker" if cands else ""
        if not cands and method in ("hough", "auto"):
            cands = self.detect_hough(gray)
            obs.method = "hough"
        obs.candidates = cands
        self._force_reinit = False
        best = self._select(cands)

        if best is not None:
            z = np.array(best[:2])
            if not self.kf.initialized or self.lost_frames > self.cfg.max_lost_frames:
                self.kf.init(z, self.cfg.measurement_noise_mm)
                self.flow.reset()
            elif self._force_reinit:
                vel = self.kf.vel
                self.kf.init(z, self.cfg.measurement_noise_mm)
                self.kf.x[2:4] = 0.5 * vel
            else:
                self.kf.update_position(z, self.cfg.measurement_noise_mm)
            obs.detected = True
            obs.measured_center_mm = z
            obs.radius_mm = best[2]
            self.lost_frames = 0
        else:
            self.lost_frames += 1

        if self.kf.initialized and self.lost_frames <= self.cfg.max_lost_frames:
            fr = self.flow.update(gray, t, self.kf.pos, self.cfg.inner_radius_mm, self.cfg.outer_radius_mm)
            obs.flow = fr
            if fr.velocity_mm_s is not None and fr.spread_mm_s < 4 * self.cfg.flow_velocity_noise:
                self.kf.update_velocity(fr.velocity_mm_s, self.cfg.flow_velocity_noise + fr.spread_mm_s)
            obs.tracking = True
            obs.center_mm = self.kf.pos
            obs.velocity_mm_s = self.kf.vel
            obs.accel_mm_s2 = self.kf.acc
            if obs.radius_mm == 0.0:
                obs.radius_mm = self.rim_radius_mm
        return obs
