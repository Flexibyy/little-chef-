"""Sparse pyramidal Lucas-Kanade optical flow around the glass rim.

Corner features (Shi-Tomasi, ``goodFeaturesToTrack``) are selected inside an
annulus that covers the glass rim and its reflections.  They are tracked into
the next frame with ``calcOpticalFlowPyrLK``; a forward-backward check rejects
unreliable tracks.  The median displacement divided by the frame interval is a
robust estimate of the glass velocity, which is fed into the Kalman filter as a
second, independent measurement (besides the detected rim position).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

import cv2
import numpy as np


@dataclass
class FlowResult:
    velocity_mm_s: Optional[np.ndarray]           # median velocity or None
    points_prev: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    points_next: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    spread_mm_s: float = 0.0                       # robust spread (MAD) of the flow vectors


class RimFlowEstimator:
    def __init__(self, px_per_mm: float, max_corners: int = 80, refresh_every: int = 5):
        self.ppm = px_per_mm
        self.max_corners = max_corners
        self.refresh_every = refresh_every
        self.prev_gray: Optional[np.ndarray] = None
        self.prev_pts: Optional[np.ndarray] = None
        self.prev_t: Optional[float] = None
        self.frame_count = 0
        self.lk_params = dict(winSize=(15, 15), maxLevel=3,
                              criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03))

    def reset(self) -> None:
        self.prev_gray = None
        self.prev_pts = None
        self.prev_t = None

    def _annulus_mask(self, shape: Tuple[int, int], center_px: np.ndarray, r_in: float, r_out: float) -> np.ndarray:
        mask = np.zeros(shape, np.uint8)
        c = (int(round(center_px[0])), int(round(center_px[1])))
        cv2.circle(mask, c, int(round(r_out)), 255, -1)
        cv2.circle(mask, c, max(int(round(r_in)), 0), 0, -1)
        return mask

    def update(self, gray: np.ndarray, t: float, glass_center_mm: Optional[np.ndarray],
               r_inner_mm: float, r_outer_mm: float) -> FlowResult:
        result = FlowResult(None)
        if glass_center_mm is None:
            self.prev_gray, self.prev_pts, self.prev_t = gray, None, t
            return result
        center_px = np.asarray(glass_center_mm) * self.ppm
        if self.prev_gray is not None and self.prev_pts is not None and len(self.prev_pts) >= 4 \
                and self.prev_t is not None and t > self.prev_t:
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(self.prev_gray, gray, self.prev_pts, None, **self.lk_params)
            back, st2, _ = cv2.calcOpticalFlowPyrLK(gray, self.prev_gray, nxt, None, **self.lk_params)
            fb = np.linalg.norm((back - self.prev_pts).reshape(-1, 2), axis=1)
            good = (st.ravel() == 1) & (st2.ravel() == 1) & (fb < 1.0)
            if np.count_nonzero(good) >= 4:
                p0 = self.prev_pts.reshape(-1, 2)[good]
                p1 = nxt.reshape(-1, 2)[good]
                disp = (p1 - p0) / self.ppm / (t - self.prev_t)        # mm/s
                # The annulus contains rim features (moving with the glass) and
                # possibly static table texture.  Split into static / moving sets:
                # if a substantial part moves, the glass velocity is the median of
                # the moving set, otherwise the glass is (almost) at rest.
                pix = np.linalg.norm(p1 - p0, axis=1)
                moving = pix > 0.6
                sel = moving if np.count_nonzero(moving) >= max(3, int(0.25 * len(pix))) else ~moving
                if np.count_nonzero(sel) < 3:
                    sel = np.ones(len(pix), bool)
                med = np.median(disp[sel], axis=0)
                mad = float(np.median(np.linalg.norm(disp[sel] - med, axis=1)))
                result = FlowResult(med, p0[sel], p1[sel], mad)
                self.prev_pts = p1.reshape(-1, 1, 2).astype(np.float32)
            else:
                self.prev_pts = None
        self.frame_count += 1
        if self.prev_pts is None or len(self.prev_pts) < self.max_corners // 3 \
                or self.frame_count % self.refresh_every == 0:
            mask = self._annulus_mask(gray.shape, center_px, (r_inner_mm - 1.5) * self.ppm,
                                      (r_outer_mm + 1.5) * self.ppm)
            pts = cv2.goodFeaturesToTrack(gray, self.max_corners, 0.01, 4, mask=mask, blockSize=5)
            self.prev_pts = pts.astype(np.float32) if pts is not None else None
        self.prev_gray = gray
        self.prev_t = t
        return result
