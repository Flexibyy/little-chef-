"""Camera input with automatic device detection and a capture thread.

The capture thread always keeps only the newest frame (no queue build-up),
which minimises latency.  Each frame is stamped with the shared monotonic
clock (:func:`dicetrack.timebase.now`) at the moment it was grabbed so that it
can be synchronised with audio samples.
"""
from __future__ import annotations

import platform
import threading
from dataclasses import dataclass
from typing import List, Optional

import cv2
import numpy as np

from ..config import CameraConfig
from ..timebase import now


@dataclass
class Frame:
    image: np.ndarray
    t: float          # capture time on the shared monotonic clock
    index: int


def _backend() -> int:
    system = platform.system()
    if system == "Windows":
        return cv2.CAP_DSHOW
    if system == "Darwin":
        return cv2.CAP_AVFOUNDATION
    return cv2.CAP_V4L2 if hasattr(cv2, "CAP_V4L2") else cv2.CAP_ANY


def list_cameras(max_index: int = 6) -> List[int]:
    """Probe camera indices and return those that deliver a frame."""
    found = []
    for i in range(max_index):
        cap = cv2.VideoCapture(i, _backend())
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(i)
        ok = False
        if cap.isOpened():
            ok, frame = cap.read()
            ok = ok and frame is not None and frame.size > 0
        cap.release()
        if ok:
            found.append(i)
    return found


class FrameSource:
    """Interface shared by the real camera and the synthetic simulator."""

    def start(self) -> None: ...
    def read(self, timeout: float = 1.0) -> Optional[Frame]: ...
    def stop(self) -> None: ...
    @property
    def frame_size(self) -> tuple: ...
    name = "source"


class CameraSource(FrameSource):
    def __init__(self, cfg: CameraConfig):
        self.cfg = cfg
        idx = cfg.device_index
        if idx < 0:
            cams = list_cameras(cfg.max_probe_index)
            if not cams:
                raise RuntimeError("No camera found. Use --simulate to run without hardware.")
            idx = cams[0]
        self.index = idx
        self.cap = cv2.VideoCapture(idx, _backend())
        if not self.cap.isOpened():
            self.cap = cv2.VideoCapture(idx)
        if not self.cap.isOpened():
            raise RuntimeError(f"Camera {idx} cannot be opened")
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.width)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.height)
        self.cap.set(cv2.CAP_PROP_FPS, cfg.fps)
        self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.name = f"camera {idx}"
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._frame: Optional[Frame] = None
        self._delivered = -1
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._count = 0

    @property
    def frame_size(self) -> tuple:
        return (int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="camera", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while self._running:
            ok = self.cap.grab()
            t = now()
            if not ok:
                continue
            ok, img = self.cap.retrieve()
            if not ok:
                continue
            with self._cond:
                self._frame = Frame(img, t, self._count)
                self._count += 1
                self._cond.notify_all()

    def read(self, timeout: float = 1.0) -> Optional[Frame]:
        with self._cond:
            if self._frame is None or self._frame.index == self._delivered:
                self._cond.wait(timeout)
            f = self._frame
            if f is None or f.index == self._delivered:
                return None
            self._delivered = f.index
            return f

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        self.cap.release()
