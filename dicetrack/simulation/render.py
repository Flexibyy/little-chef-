"""Synthetic camera images and microphone signals for a :class:`Scenario`.

The renderer draws the table top-down at high resolution (felt texture, die
with pips, transparent glass with a bright rim and specular highlights) and
projects it into an oblique camera view with a homography, adding sensor noise.
This exercises the complete vision chain including calibration.

The audio synthesiser produces: background noise, band-limited sliding noise
proportional to the glass speed and, for every ground-truth wall collision,
a ringing glass "clink" (damped high-frequency partials) whose amplitude
grows with the impact speed.
"""
from __future__ import annotations

from typing import Optional, Tuple

import cv2
import numpy as np

from ..config import AppConfig
from .scenario import Scenario


class SceneRenderer:
    def __init__(self, cfg: AppConfig, image_size: Tuple[int, int] = (960, 720), render_ppm: float = 2.0,
                 seed: int = 0, noise_std: float = 2.0):
        self.cfg = cfg
        self.size = image_size
        self.ppm = render_ppm
        self.noise_std = noise_std
        self.rng = np.random.default_rng(seed)
        W, H = cfg.surface.width_mm, cfg.surface.height_mm
        self.tex_size = (int(W * render_ppm), int(H * render_ppm))
        tex = np.zeros((self.tex_size[1], self.tex_size[0], 3), np.float32)
        tex[:] = (60, 85, 40)                                # dark green felt (BGR)
        noise = self.rng.normal(0, 6, tex.shape[:2]).astype(np.float32)
        noise = cv2.GaussianBlur(noise, (0, 0), 1.5)
        tex += noise[..., None]
        self.table = np.clip(tex, 0, 255).astype(np.uint8)
        # camera corner positions of the surface (oblique view)
        w, h = image_size
        self.image_corners = np.array([[0.17 * w, 0.12 * h], [0.85 * w, 0.10 * h],
                                       [0.95 * w, 0.92 * h], [0.06 * w, 0.90 * h]], dtype=np.float32)
        src = np.array([[0, 0], [self.tex_size[0] - 1, 0], [self.tex_size[0] - 1, self.tex_size[1] - 1],
                        [0, self.tex_size[1] - 1]], dtype=np.float32)
        self.H_tex2img = cv2.getPerspectiveTransform(src, self.image_corners)
        self.backdrop = np.full((h, w, 3), (150, 150, 155), np.uint8)
        self.backdrop[:] = np.clip(self.backdrop.astype(np.int16)
                                   + self.rng.normal(0, 4, self.backdrop.shape).astype(np.int16), 0, 255).astype(np.uint8)
        self.mask = cv2.warpPerspective(np.full(self.tex_size[::-1], 255, np.uint8), self.H_tex2img, (w, h),
                                        flags=cv2.INTER_NEAREST)

    # ------------------------------------------------------------- drawing
    def _px(self, mm) -> Tuple[int, int]:
        return int(round(mm[0] * self.ppm * 16)), int(round(mm[1] * self.ppm * 16))

    def draw_die(self, img: np.ndarray, pos: np.ndarray, angle: float) -> None:
        e = self.cfg.dice.edge_mm
        c, s = np.cos(angle), np.sin(angle)
        Rm = np.array([[c, -s], [s, c]])
        corners = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * (e / 2)
        pts = (corners @ Rm.T + pos) * self.ppm
        cv2.fillConvexPoly(img, np.round(pts * 16).astype(np.int32), (235, 238, 240), cv2.LINE_AA, 4)
        cv2.polylines(img, [np.round(pts * 16).astype(np.int32)], True, (180, 180, 185), 1, cv2.LINE_AA, 4)
        for dx, dy in [(-0.25, -0.25), (0.25, 0.25), (0, 0), (0.25, -0.25), (-0.25, 0.25)]:
            p = (np.array([dx, dy]) * e) @ Rm.T + pos
            cv2.circle(img, self._px(p), int(e * 0.07 * self.ppm * 16), (30, 30, 35), -1, cv2.LINE_AA, 4)

    def draw_glass(self, img: np.ndarray, center: np.ndarray, origin_mm: np.ndarray = np.zeros(2)) -> np.ndarray:
        """Draw the glass into ``img`` whose top-left corner is at ``origin_mm``."""
        g = self.cfg.glass
        center = np.asarray(center, float) - origin_mm
        overlay = img.copy()
        ri, ro = g.inner_radius_mm, g.outer_radius_mm
        rm = 0.5 * (ri + ro)
        cv2.circle(overlay, self._px(center), int(rm * self.ppm * 16), (225, 230, 230),
                   max(1, int((ro - ri) * self.ppm)), cv2.LINE_AA, 4)
        img = cv2.addWeighted(overlay, 0.75, img, 0.25, 0)
        cv2.circle(img, self._px(center), int(ro * self.ppm * 16), (40, 40, 40), 1, cv2.LINE_AA, 4)
        # specular highlights on the rim -> trackable features for optical flow
        for k, a in enumerate(np.linspace(0, 2 * np.pi, 9, endpoint=False)):
            p = center + (rm + (0.8 if k % 2 else -0.8)) * np.array([np.cos(a + 0.3), np.sin(a + 0.3)])
            cv2.circle(img, self._px(p), int(1.1 * self.ppm * 16), (255, 255, 255) if k % 2 else (20, 20, 20),
                       -1, cv2.LINE_AA, 4)
        # slight brightening of the interior (glass reflection)
        inner = np.zeros(img.shape[:2], np.uint8)
        cv2.circle(inner, self._px(center), int(ri * self.ppm * 16), 255, -1, cv2.LINE_AA, 4)
        img = np.where(inner[..., None] > 0, cv2.add(img, (10, 10, 10, 0)), img)
        return img

    def _roi(self, center: np.ndarray, radius_mm: float) -> Tuple[int, int, int, int]:
        x0 = int(max(0, (center[0] - radius_mm) * self.ppm))
        y0 = int(max(0, (center[1] - radius_mm) * self.ppm))
        x1 = int(min(self.tex_size[0], (center[0] + radius_mm) * self.ppm + 1))
        y1 = int(min(self.tex_size[1], (center[1] + radius_mm) * self.ppm + 1))
        return x0, y0, x1, y1

    def render(self, glass_pos: Optional[np.ndarray], die_pos: Optional[np.ndarray], die_angle: float = 0.0,
               die_visible: bool = True) -> np.ndarray:
        top = self.table.copy()
        if glass_pos is not None:
            x0, y0, x1, y1 = self._roi(glass_pos, self.cfg.glass.outer_radius_mm + 4.0)
            crop = top[y0:y1, x0:x1].copy()
            org = np.array([x0, y0]) / self.ppm
            if die_pos is not None and die_visible:
                self.draw_die(crop, np.asarray(die_pos) - org, die_angle)
            crop = self.draw_glass(crop, glass_pos, org)
            top[y0:y1, x0:x1] = crop
        elif die_pos is not None and die_visible:
            self.draw_die(top, die_pos, die_angle)
        w, h = self.size
        cam = cv2.warpPerspective(top, self.H_tex2img, (w, h), flags=cv2.INTER_LINEAR)
        out = np.where(self.mask[..., None] > 0, cam, self.backdrop)
        if self.noise_std > 0:
            if not hasattr(self, "_noise_bank"):
                self._noise_bank = [self.rng.normal(0, self.noise_std, out.shape).astype(np.int16) for _ in range(6)]
                self._noise_i = 0
            self._noise_i = (self._noise_i + 1) % len(self._noise_bank)
            out = np.clip(out.astype(np.int16) + self._noise_bank[self._noise_i], 0, 255).astype(np.uint8)
        return out

    def render_scenario(self, sc: Scenario, t: float, with_glass: bool = True) -> np.ndarray:
        g, d, a = sc.at(t)
        return self.render(g if with_glass else None, d, a, die_visible=t < sc.hide_from)


# ------------------------------------------------------------------ audio
def synthesize_audio(sc: Scenario, sample_rate: int = 44100, seed: int = 0, noise_dbfs: float = -62.0,
                     impact_gain: float = 1.0, slide_gain: float = 1.0) -> np.ndarray:
    rng = np.random.default_rng(seed + 1000)
    n = int(sc.t[-1] * sample_rate) + 1
    out = rng.normal(0, 10 ** (noise_dbfs / 20), n).astype(np.float64)
    # sliding noise ~ glass speed, low-passed noise
    ts = np.arange(n) / sample_rate
    speed = np.hypot(*np.gradient(sc.glass, sc.dt, axis=0).T)
    sp = np.interp(ts, sc.t, speed)
    slide = rng.normal(0, 1, n)
    k = np.ones(8) / 8.0
    slide = np.convolve(slide, k, mode="same")
    out += slide_gain * 0.004 * np.clip(sp / 500.0, 0, 2) * slide
    # impacts: merge collisions closer than 8 ms
    merged = []
    for tc, v in sc.collisions:
        if merged and tc - merged[-1][0] < 0.008:
            merged[-1] = (merged[-1][0], max(merged[-1][1], v))
        else:
            merged.append((tc, v))
    L = int(0.08 * sample_rate)
    tt = np.arange(L) / sample_rate
    for tc, v in merged:
        if v < 60.0:
            continue
        amp = impact_gain * np.clip(v / 1500.0, 0.0, 0.8)
        f = rng.uniform(0.95, 1.05)
        ring = (np.sin(2 * np.pi * 4300 * f * tt) + 0.7 * np.sin(2 * np.pi * 6650 * f * tt + 1.0)
                + 0.5 * np.sin(2 * np.pi * 8900 * f * tt + 2.0)) * np.exp(-tt / 0.012)
        click = rng.normal(0, 1, L) * np.exp(-tt / 0.0015)
        sig = amp * (0.6 * ring + 0.5 * click)
        i0 = int(tc * sample_rate)
        i1 = min(n, i0 + L)
        out[i0:i1] += sig[: i1 - i0]
    return np.clip(out, -1.0, 1.0).astype(np.float32)
