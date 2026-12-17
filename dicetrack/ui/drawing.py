"""Rendering of the user interface panels (pure OpenCV drawing, no logic).

Layout::

    +---------------------------+----------------------+
    |  live camera + overlays   |  2-D board (top view) |
    +---------------------------+----------------------+
    |  status bar: FPS, latency, confidence, audio meter + spectrum   |
    +-----------------------------------------------------------------+
"""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import cv2
import numpy as np

from ..calibration import SurfaceCalibration
from ..config import AppConfig
from ..pipeline import PipelineResult

FONT = cv2.FONT_HERSHEY_SIMPLEX
C_GLASS = (255, 200, 60)
C_DIE = (80, 220, 255)
C_EST = (0, 165, 255)
C_PRED = (60, 60, 255)
C_TRAJ = (200, 120, 255)
C_TRUTH = (120, 255, 120)
C_TEXT = (235, 235, 235)


def _pt(p) -> Tuple[int, int]:
    return int(round(float(p[0]))), int(round(float(p[1])))


def put_text(img, text, org, scale=0.5, color=C_TEXT, thick=1, box: bool = False):
    """Draw text; with ``box`` a dark background rectangle improves readability on images."""
    if box:
        (w, h), base = cv2.getTextSize(text, FONT, scale, thick)
        x, y = _pt(org)
        cv2.rectangle(img, (x - 3, y - h - 4), (x + w + 3, y + base + 2), (0, 0, 0), -1)
    cv2.putText(img, text, _pt(org), FONT, scale, color, thick, cv2.LINE_AA)


def ellipse_points(center, cov: np.ndarray, n_sigma: float = 2.0, n: int = 48) -> np.ndarray:
    evals, evecs = np.linalg.eigh(cov)
    evals = np.maximum(evals, 1e-9)
    a = np.linspace(0, 2 * np.pi, n)
    circle = np.stack([np.cos(a), np.sin(a)], axis=1)
    return center + (circle * (n_sigma * np.sqrt(evals))) @ evecs.T


def circle_points(center, r: float, n: int = 64) -> np.ndarray:
    a = np.linspace(0, 2 * np.pi, n)
    return np.asarray(center) + r * np.stack([np.cos(a), np.sin(a)], axis=1)


# --------------------------------------------------------------------------
# Camera panel
# --------------------------------------------------------------------------
def draw_camera_panel(res: PipelineResult, calib: SurfaceCalibration, cfg: AppConfig,
                      show_flow: bool = True) -> np.ndarray:
    img = res.frame.image.copy()
    quad = calib.image_corners.astype(np.int32)
    cv2.polylines(img, [quad], True, (200, 200, 200), 1, cv2.LINE_AA)

    def poly_mm(pts_mm, color, thick=1, closed=True):
        pts = calib.mm_to_img(np.asarray(pts_mm)).astype(np.int32)
        cv2.polylines(img, [pts], closed, color, thick, cv2.LINE_AA)

    g = res.glass
    if g.center_mm is not None:
        poly_mm(circle_points(g.center_mm, cfg.glass.outer_radius_mm), C_GLASS, 2)
        poly_mm(circle_points(g.center_mm, cfg.glass.inner_radius_mm), C_GLASS, 1)
        c_img = calib.mm_to_img(g.center_mm[None])[0]
        tip = calib.mm_to_img((g.center_mm + g.velocity_mm_s * 0.1)[None])[0]
        cv2.arrowedLine(img, _pt(c_img), _pt(tip), C_GLASS, 2, cv2.LINE_AA, tipLength=0.25)
        if show_flow and g.flow is not None and len(g.flow.points_prev):
            p0 = calib.mm_to_img(calib.rect_to_mm(g.flow.points_prev))
            p1 = calib.mm_to_img(calib.rect_to_mm(g.flow.points_next))
            for a, b in zip(p0, p1):
                d = b - a
                cv2.line(img, _pt(a), _pt(a + 3 * d), (0, 255, 0), 1, cv2.LINE_AA)
                cv2.circle(img, _pt(a), 1, (0, 255, 0), -1)
    if res.die is not None:
        cnt_mm = calib.rect_to_mm(res.die.contour_px.reshape(-1, 2))
        poly_mm(cnt_mm, C_DIE, 2)
    if res.estimate is not None:
        e = calib.mm_to_img(np.asarray(res.estimate)[None])[0]
        cv2.drawMarker(img, _pt(e), C_EST, cv2.MARKER_CROSS, 14, 2, cv2.LINE_AA)
    p = res.prediction
    if p is not None:
        poly_mm(ellipse_points(p.mode, p.cov, 2.0), C_PRED, 1)
        m = calib.mm_to_img(p.mode[None])[0]
        cv2.drawMarker(img, _pt(m), C_PRED, cv2.MARKER_TILTED_CROSS, 16, 2, cv2.LINE_AA)
    put_text(img, "Kamera (live)", (10, 24), 0.6, box=True)
    return img


# --------------------------------------------------------------------------
# Board panel
# --------------------------------------------------------------------------
class BoardView:
    def __init__(self, cfg: AppConfig, calib: SurfaceCalibration, height_px: int):
        self.cfg = cfg
        self.calib = calib
        self.h = height_px
        self.margin = 10
        self.s = (height_px - 2 * self.margin) / calib.height_mm       # px per mm
        self.w = int(calib.width_mm * self.s + 2 * self.margin)

    def to_px(self, mm) -> np.ndarray:
        return np.asarray(mm, float) * self.s + self.margin

    def to_mm(self, px) -> np.ndarray:
        return (np.asarray(px, float) - self.margin) / self.s

    def draw(self, res: PipelineResult, show_particles: bool = True, show_traj: bool = True,
             truth: Optional[dict] = None) -> np.ndarray:
        cfg = self.cfg
        img = np.full((self.h, self.w, 3), 28, np.uint8)
        # dimmed rectified camera image as background
        bg = cv2.resize(res.rect, (int(self.calib.width_mm * self.s), int(self.calib.height_mm * self.s)))
        img[self.margin:self.margin + bg.shape[0], self.margin:self.margin + bg.shape[1]] = (bg * 0.35).astype(np.uint8)
        # 50 mm grid
        for x in np.arange(0, self.calib.width_mm + 1e-6, 50):
            cv2.line(img, _pt(self.to_px((x, 0))), _pt(self.to_px((x, self.calib.height_mm))), (70, 70, 70), 1)
        for y in np.arange(0, self.calib.height_mm + 1e-6, 50):
            cv2.line(img, _pt(self.to_px((0, y))), _pt(self.to_px((self.calib.width_mm, y))), (70, 70, 70), 1)
        cv2.rectangle(img, _pt(self.to_px((0, 0))), _pt(self.to_px((self.calib.width_mm, self.calib.height_mm))),
                      (160, 160, 160), 1)

        def poly(pts_mm, color, thick=1, closed=True):
            cv2.polylines(img, [np.round(self.to_px(pts_mm)).astype(np.int32)], closed, color, thick, cv2.LINE_AA)

        g = res.glass
        if g.center_mm is not None:
            poly(circle_points(g.center_mm, cfg.glass.inner_radius_mm), C_GLASS, 2)
            c = self.to_px(g.center_mm)
            cv2.arrowedLine(img, _pt(c), _pt(c + g.velocity_mm_s * 0.1 * self.s), C_GLASS, 2, cv2.LINE_AA, tipLength=0.2)
            cv2.arrowedLine(img, _pt(c), _pt(c + g.accel_mm_s2 * 0.004 * self.s), (255, 120, 0), 1, cv2.LINE_AA,
                            tipLength=0.2)

        if show_particles and res.particles is not None:
            w = res.particle_weights
            wn = w / max(w.max(), 1e-12)
            for p, a in zip(self.to_px(res.particles), wn):
                col = (int(80 + 100 * a), int(80 + 100 * a), int(120 + 135 * a))
                cv2.circle(img, _pt(p), 1, col, -1)

        p = res.prediction
        if p is not None:
            if show_traj:
                for tr in p.trajectories:
                    if len(tr) > 1:
                        poly(tr, C_TRAJ, 1, closed=False)
            for q in self.to_px(p.final_positions[:200]):
                cv2.circle(img, _pt(q), 1, (90, 90, 255), -1)
            poly(ellipse_points(p.mode, p.cov, 2.0), C_PRED, 2)
            poly(circle_points(p.mode, p.r90, 40), (100, 100, 200), 1)
            cv2.drawMarker(img, _pt(self.to_px(p.mode)), C_PRED, cv2.MARKER_TILTED_CROSS, 18, 2, cv2.LINE_AA)
            half = cfg.dice.edge_mm / 2
            cv2.rectangle(img, _pt(self.to_px(p.mode - half)), _pt(self.to_px(p.mode + half)), C_PRED, 1)

        if res.estimate is not None:
            if res.estimate_cov is not None:
                poly(ellipse_points(res.estimate, res.estimate_cov, 2.0), C_EST, 1)
            cv2.drawMarker(img, _pt(self.to_px(res.estimate)), C_EST, cv2.MARKER_CROSS, 14, 2, cv2.LINE_AA)
        if res.die is not None:
            cv2.circle(img, _pt(self.to_px(res.die.center_mm)), int(cfg.dice.edge_mm * 0.5 * self.s), C_DIE, 2)

        if truth is not None:
            cv2.circle(img, _pt(self.to_px(truth["die"])), 4, C_TRUTH, 1, cv2.LINE_AA)
            cv2.drawMarker(img, _pt(self.to_px(truth["final"])), C_TRUTH, cv2.MARKER_DIAMOND, 12, 1, cv2.LINE_AA)

        # zoomed inset around the glass
        if g.center_mm is not None:
            r = cfg.glass.outer_radius_mm + 12.0
            a = np.round(self.to_px(g.center_mm - r)).astype(int)
            b = np.round(self.to_px(g.center_mm + r)).astype(int)
            a = np.clip(a, 0, [self.w - 1, self.h - 1])
            b = np.clip(b, 0, [self.w, self.h])
            if b[0] - a[0] > 4 and b[1] - a[1] > 4:
                size = int(min(self.h * 0.42, 240))
                inset = cv2.resize(img[a[1]:b[1], a[0]:b[0]], (size, size), interpolation=cv2.INTER_LINEAR)
                x0, y0 = self.w - size - 12, 34
                img[y0:y0 + size, x0:x0 + size] = inset
                cv2.rectangle(img, (x0 - 1, y0 - 1), (x0 + size, y0 + size), (200, 200, 200), 1)
                put_text(img, "Zoom Glas", (x0, y0 - 6), 0.42)
        put_text(img, "Spielflaeche (mm, Draufsicht)", (12, 22), 0.55)
        y = self.h - 12
        legend = [("Glas", C_GLASS), ("Schaetzung", C_EST), ("Vorhersage", C_PRED), ("Bahnen", C_TRAJ)]
        if truth is not None:
            legend.append(("Wahrheit (Sim)", C_TRUTH))
        x = 12
        for name, col in legend:
            cv2.rectangle(img, (x, y - 9), (x + 10, y + 1), col, -1)
            put_text(img, name, (x + 14, y), 0.42)
            x += 22 + 9 * len(name)
        return img


# --------------------------------------------------------------------------
# Status bar
# --------------------------------------------------------------------------
def draw_status_bar(width: int, res: PipelineResult, extra: Sequence[str] = (), recent_events=(),
                    height: int = 120) -> np.ndarray:
    img = np.full((height, width, 3), 22, np.uint8)
    p = res.prediction
    col1 = [
        f"FPS: {res.fps:5.1f}   Verarbeitung: {res.process_ms:5.1f} ms   Latenz: {res.latency_ms:5.1f} ms",
        f"Glas: {'erkannt' if res.glass.detected else ('verfolgt' if res.glass.tracking else 'nicht gefunden')}"
        f"   v = {res.glass.speed:6.0f} mm/s   |a| = {np.hypot(*res.glass.accel_mm_s2):7.0f} mm/s^2",
        f"Wuerfel: {res.die_status:8s}   ESS: {res.ess:5.0f}",
    ]
    if p is not None:
        col1.append(f"Endposition: ({p.mode[0]:6.1f}, {p.mode[1]:6.1f}) mm   rel. Glas: "
                    f"({p.relative_to_glass[0]:+5.1f}, {p.relative_to_glass[1]:+5.1f})")
        col1.append(f"Konfidenz: {100 * p.confidence:5.1f} %   r50 = {p.r50:4.1f} mm   r90 = {p.r90:4.1f} mm"
                    f"   Rollout: {p.compute_ms:4.0f} ms")
    else:
        col1.append("Endposition: -")
    for i, line in enumerate(list(col1) + list(extra)):
        put_text(img, line, (10, 18 + 19 * i), 0.47)
    # audio meter
    x0 = width - 330
    lvl = np.clip((res.audio_level_dbfs + 90) / 90, 0, 1)
    cv2.rectangle(img, (x0, 10), (x0 + 12, height - 10), (60, 60, 60), 1)
    hh = int((height - 22) * lvl)
    cv2.rectangle(img, (x0 + 1, height - 11 - hh), (x0 + 11, height - 11), (0, 200, 0), -1)
    if res.audio_bands is not None:
        bands = res.audio_bands
        bw = 8
        for i, b in enumerate(bands):
            v = np.clip((b + 110) / 80, 0, 1)
            hb = int((height - 40) * v)
            x = x0 + 22 + i * (bw + 1)
            cv2.rectangle(img, (x, height - 12 - hb), (x + bw, height - 12), (200, 160, 60), -1)
        put_text(img, f"Audio  Gleiten: {res.sliding_level:.2f}", (x0 + 22, 22), 0.42)
    for i, (kind, age) in enumerate(list(recent_events)[-3:]):
        color = (60, 60, 255) if kind == "glass_impact" else (60, 200, 255)
        put_text(img, f"{kind} ({age:.1f}s)", (x0 + 22, 40 + 16 * i), 0.42, color)
    return img


def compose(cam: np.ndarray, board: np.ndarray, status_fn) -> np.ndarray:
    h = board.shape[0]
    scale = h / cam.shape[0]
    cam_r = cv2.resize(cam, (int(cam.shape[1] * scale), h), interpolation=cv2.INTER_AREA)
    top = np.hstack([cam_r, board])
    bar = status_fn(top.shape[1])
    return np.vstack([top, bar]), cam_r.shape[1], scale
