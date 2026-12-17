"""Microphone input with automatic device detection (PortAudio via ``sounddevice``).

The PortAudio callback only copies the samples together with their capture
time into a lock-free deque; the DSP runs in the processing thread.

Time synchronisation: PortAudio reports ``inputBufferAdcTime`` - the time the
first sample of the block hit the ADC - on the stream clock.  In every callback
the offset between the stream clock and the shared monotonic clock is
estimated (``now() - currentTime``) and smoothed, so block timestamps are
converted to the same time base as the video frames.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, List, Optional, Tuple

import numpy as np

from ..config import AudioConfig
from ..timebase import now

try:  # optional dependency: the application works without a microphone
    import sounddevice as sd  # type: ignore
except Exception:  # pragma: no cover - depends on system PortAudio
    sd = None


def list_input_devices() -> List[Tuple[int, str]]:
    if sd is None:
        return []
    try:
        devs = sd.query_devices()
    except Exception:
        return []
    return [(i, d["name"]) for i, d in enumerate(devs) if d.get("max_input_channels", 0) > 0]


def auto_select_device() -> Optional[int]:
    if sd is None:
        return None
    try:
        default_in = sd.default.device[0]
        if default_in is not None and default_in >= 0:
            info = sd.query_devices(default_in)
            if info.get("max_input_channels", 0) > 0:
                return int(default_in)
    except Exception:
        pass
    devs = list_input_devices()
    return devs[0][0] if devs else None


class MicrophoneSource:
    def __init__(self, cfg: AudioConfig):
        if sd is None:
            raise RuntimeError("sounddevice/PortAudio not available")
        self.cfg = cfg
        dev = cfg.device_index if cfg.device_index >= 0 else auto_select_device()
        if dev is None:
            raise RuntimeError("No microphone found")
        self.device = dev
        info = sd.query_devices(dev)
        self.name = str(info["name"])
        self.sample_rate = int(cfg.sample_rate or info["default_samplerate"])
        self.queue: Deque[Tuple[np.ndarray, float]] = deque(maxlen=int(cfg.buffer_seconds * self.sample_rate / cfg.block_size) + 8)
        self._offset: Optional[float] = None
        self.stream = sd.InputStream(device=dev, channels=1, samplerate=self.sample_rate,
                                     blocksize=cfg.block_size, dtype="float32", latency="low",
                                     callback=self._callback)

    def _callback(self, indata, frames, time_info, status) -> None:  # pragma: no cover - realtime
        t_now = now()
        try:
            cur = float(time_info.currentTime)
            adc = float(time_info.inputBufferAdcTime)
        except Exception:
            cur = adc = 0.0
        if cur > 0 and adc > 0:
            off = t_now - cur
            self._offset = off if self._offset is None else 0.98 * self._offset + 0.02 * off
            t_first = adc + self._offset
        else:
            t_first = t_now - frames / self.sample_rate
        self.queue.append((indata[:, 0].copy(), t_first))

    def start(self) -> None:
        self.stream.start()

    def stop(self) -> None:
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass

    def drain(self) -> List[Tuple[np.ndarray, float]]:
        out = []
        while self.queue:
            out.append(self.queue.popleft())
        return out
