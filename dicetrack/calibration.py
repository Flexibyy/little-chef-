"""Calibration of the play surface to a metric 2-D coordinate system.

The four corners of a rectangular play area (e.g. a mat or a sheet of paper of
known size) are located in the camera image, either automatically (largest
convex quadrilateral) or by mouse clicks.  From these four correspondences a
planar homography ``H`` is computed (Direct Linear Transform as implemented
by ``cv2.getPerspectiveTransform``).

Coordinate systems:

* *image*     - raw camera pixels
* *surface*   - millimetres on the table, origin at the top-left corner,
                x to the right, y downwards (same orientation as the image)
* *rectified* - pixels of the top-down image, ``rect = surface * px_per_mm``

An image of the empty surface (rectified) is stored as background reference
for die detection.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np


def order_corners(pts: np.ndarray) -> np.ndarray:
    """Order 4 points as top-left, top-right, bottom-right, bottom-left."""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    tl = pts[np.argmin(s)]
    br = pts[np.argmax(s)]
    tr = pts[np.argmin(d)]
    bl = pts[np.argmax(d)]
    return np.array([tl, tr, br, bl], dtype=np.float32)


@dataclass
class SurfaceCalibration:
    image_corners: np.ndarray                 # (4,2) TL, TR, BR, BL in camera pixels
    width_mm: float
    height_mm: float
    px_per_mm: float = 1.5
    image_size: Tuple[int, int] = (0, 0)      # (w, h) of camera frames
    background: Optional[np.ndarray] = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.image_corners = order_corners(self.image_corners)
        surf = np.array([[0, 0], [self.width_mm, 0], [self.width_mm, self.height_mm], [0, self.height_mm]],
                        dtype=np.float32)
        self.H_img2mm = cv2.getPerspectiveTransform(self.image_corners, surf)
        self.H_mm2img = np.linalg.inv(self.H_img2mm)
        S = np.diag([self.px_per_mm, self.px_per_mm, 1.0])
        self.H_img2rect = S @ self.H_img2mm
        self.rect_size = (int(round(self.width_mm * self.px_per_mm)), int(round(self.height_mm * self.px_per_mm)))

    # ---------------------------------------------------------- transforms
    def img_to_mm(self, pts: np.ndarray) -> np.ndarray:
        pts = np.asarray(pts, dtype=np.float64).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(pts, self.H_img2mm).reshape(-1, 2)

    def mm_to_img(self, pts: np.ndarray) -> np.ndarray:
        pts = np.asarray(pts, dtype=np.float64).reshape(-1, 1, 2)
        return cv2.perspectiveTransform(pts, self.H_mm2img).reshape(-1, 2)

    def mm_to_rect(self, pts: np.ndarray) -> np.ndarray:
        return np.asarray(pts, dtype=np.float64) * self.px_per_mm

    def rect_to_mm(self, pts: np.ndarray) -> np.ndarray:
        return np.asarray(pts, dtype=np.float64) / self.px_per_mm

    def warp(self, frame: np.ndarray) -> np.ndarray:
        """Rectify a camera frame into a top-down metric image."""
        return cv2.warpPerspective(frame, self.H_img2rect, self.rect_size, flags=cv2.INTER_LINEAR,
                                   borderMode=cv2.BORDER_REPLICATE)

    def reprojection_error(self) -> float:
        surf = np.array([[0, 0], [self.width_mm, 0], [self.width_mm, self.height_mm], [0, self.height_mm]])
        back = self.mm_to_img(surf)
        return float(np.mean(np.linalg.norm(back - self.image_corners, axis=1)))

    # ---------------------------------------------------------------- IO
    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "image_corners": self.image_corners.tolist(),
            "width_mm": self.width_mm,
            "height_mm": self.height_mm,
            "px_per_mm": self.px_per_mm,
            "image_size": list(self.image_size),
        }
        if self.background is not None:
            bg_path = path.with_suffix(".background.png")
            cv2.imwrite(str(bg_path), self.background)
            data["background"] = bg_path.name
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> Optional["SurfaceCalibration"]:
        path = Path(path)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        cal = cls(np.array(data["image_corners"], dtype=np.float32), float(data["width_mm"]),
                  float(data["height_mm"]), float(data.get("px_per_mm", 1.5)),
                  tuple(data.get("image_size", (0, 0))))
        if "background" in data:
            bg = cv2.imread(str(path.parent / data["background"]), cv2.IMREAD_COLOR)
            if bg is not None and (bg.shape[1], bg.shape[0]) == cal.rect_size:
                cal.background = bg
        return cal

    @classmethod
    def full_frame(cls, frame_size: Tuple[int, int], width_mm: float, height_mm: float,
                   px_per_mm: float) -> "SurfaceCalibration":
        """Fallback: treat the whole image as the surface (no perspective)."""
        w, h = frame_size
        corners = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
        return cls(corners, width_mm, height_mm, px_per_mm, (w, h))


# ------------------------------------------------------------------------
# Automatic corner detection
# ------------------------------------------------------------------------
def detect_surface_corners(frame: np.ndarray, min_area_ratio: float = 0.15) -> Optional[np.ndarray]:
    """Find the largest convex quadrilateral (the play mat / paper) in ``frame``.

    Pipeline: grey -> bilateral filter -> Canny -> dilate -> contours ->
    ``approxPolyDP`` -> keep convex 4-gons above ``min_area_ratio`` of the image.
    Falls back to Otsu thresholding if the edge based search fails.
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    img_area = gray.shape[0] * gray.shape[1]
    blur = cv2.bilateralFilter(gray, 9, 50, 50)
    candidates: List[np.ndarray] = []
    edges = cv2.Canny(blur, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)
    _, otsu = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    for mask in (edges, otsu, 255 - otsu):
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            area = cv2.contourArea(c)
            if area < min_area_ratio * img_area or area > 0.995 * img_area:
                continue
            peri = cv2.arcLength(c, True)
            approx = cv2.approxPolyDP(c, 0.02 * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                candidates.append(approx.reshape(4, 2))
        if candidates:
            break
    if not candidates:
        return None
    best = max(candidates, key=lambda q: cv2.contourArea(q.astype(np.float32)))
    # sub-pixel refinement of the corners
    pts = best.astype(np.float32).reshape(-1, 1, 2)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.01)
    try:
        cv2.cornerSubPix(gray, pts, (5, 5), (-1, -1), crit)
    except cv2.error:
        pass
    return order_corners(pts.reshape(4, 2))


def capture_background(frames: Sequence[np.ndarray], calib: SurfaceCalibration) -> np.ndarray:
    """Median of several rectified frames of the empty surface (robust to noise)."""
    rect = [calib.warp(f) for f in frames]
    return np.median(np.stack(rect, axis=0), axis=0).astype(np.uint8)
