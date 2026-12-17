"""Detection of the die while it is visible (classical segmentation only).

Two segmentation modes:

* ``background`` - absolute difference between the rectified frame and the
  stored image of the empty surface, Otsu-limited threshold.
* ``color``      - HSV range segmentation (e.g. white die on dark felt).

The binary mask is cleaned with morphological opening/closing.  The glass rim
(known position from the tracker) is masked out so that it cannot merge with the
die.  Each contour is scored by geometric features:

* area relative to the expected ``edge^2`` (perspective-free after rectification)
* aspect ratio of the minimum-area rectangle (a die seen from above is square)
* solidity ``area / convex hull area``

The best scoring contour is returned with its centroid (image moments),
orientation and a quality value in [0, 1].
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

from ..config import DiceConfig


@dataclass
class DiceDetection:
    center_mm: np.ndarray
    angle_deg: float
    side_mm: float
    quality: float
    contour_px: np.ndarray


class DiceDetector:
    def __init__(self, cfg: DiceConfig, px_per_mm: float):
        self.cfg = cfg
        self.ppm = px_per_mm
        self.background: Optional[np.ndarray] = None
        self._kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))

    def set_background(self, bg: Optional[np.ndarray]) -> None:
        self.background = None if bg is None else cv2.GaussianBlur(bg, (5, 5), 0)

    def segment(self, rect_bgr: np.ndarray) -> np.ndarray:
        if self.cfg.detection_method == "background" and self.background is not None \
                and self.background.shape == rect_bgr.shape:
            cur = cv2.GaussianBlur(rect_bgr, (5, 5), 0)
            diff = cv2.absdiff(cur, self.background)
            diff = np.max(diff, axis=2)
            _, mask = cv2.threshold(diff, self.cfg.bg_diff_threshold, 255, cv2.THRESH_BINARY)
        else:
            hsv = cv2.cvtColor(rect_bgr, cv2.COLOR_BGR2HSV)
            mask = cv2.inRange(hsv, np.array(self.cfg.hsv_low), np.array(self.cfg.hsv_high))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self._kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, self._kernel, iterations=2)
        return mask

    def detect(self, rect_bgr: np.ndarray, glass_center_mm: Optional[np.ndarray] = None,
               glass_inner_mm: float = 0.0, glass_outer_mm: float = 0.0) -> Optional[DiceDetection]:
        mask = self.segment(rect_bgr)
        if glass_center_mm is not None and glass_outer_mm > 0:
            c = tuple(int(round(v)) for v in np.asarray(glass_center_mm) * self.ppm)
            r_mid = 0.5 * (glass_inner_mm + glass_outer_mm) * self.ppm
            thick = int(round((glass_outer_mm - glass_inner_mm + 3.0) * self.ppm))
            cv2.circle(mask, c, int(round(r_mid)), 0, max(thick, 2))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        expected = (self.cfg.edge_mm * self.ppm) ** 2
        best: Optional[DiceDetection] = None
        best_score = 0.0
        for c in contours:
            area = cv2.contourArea(c)
            if area < self.cfg.min_area_factor * expected or area > self.cfg.max_area_factor * expected:
                continue
            (cx, cy), (w, h), ang = cv2.minAreaRect(c)
            if min(w, h) <= 0:
                continue
            aspect = max(w, h) / min(w, h)
            if aspect > self.cfg.max_aspect:
                continue
            hull = cv2.convexHull(c)
            solidity = area / max(cv2.contourArea(hull), 1e-6)
            if solidity < self.cfg.min_solidity:
                continue
            area_score = np.exp(-abs(np.log(area / expected)) * 1.5)
            score = area_score * (1.0 / aspect) * solidity
            if score > best_score:
                M = cv2.moments(c)
                if M["m00"] <= 0:
                    continue
                center = np.array([M["m10"] / M["m00"], M["m01"] / M["m00"]]) / self.ppm
                best_score = score
                best = DiceDetection(center, float(ang), float(np.sqrt(area) / self.ppm), float(score), c)
        return best
