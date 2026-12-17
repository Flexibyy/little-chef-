"""Frame and audio sources driven by synthetic scenarios (drop-in replacements
for the camera and microphone, used by ``--simulate`` and the test-suite)."""
from __future__ import annotations

import time
from typing import List, Optional, Tuple

import numpy as np

from ..config import AppConfig
from ..timebase import now
from ..vision.camera import Frame, FrameSource
from .render import SceneRenderer, synthesize_audio
from .scenario import Scenario, ScenarioSpec, generate_scenario


class SimulatedWorld(FrameSource):
    """Synthetic camera.  In ``realtime`` mode frames are paced with the wall
    clock; otherwise frames are produced as fast as possible with exact,
    deterministic timestamps (offline testing)."""

    name = "simulator"

    def __init__(self, cfg: AppConfig, seed: int = 0, fps: float = 60.0, realtime: bool = True,
                 spec: Optional[ScenarioSpec] = None, loop: bool = True, with_audio: bool = True,
                 empty_lead_s: float = 0.0):
        self.cfg = cfg
        self.fps = fps
        self.realtime = realtime
        self.loop = loop
        self.seed = seed
        self.with_audio = with_audio
        self.spec_template = spec
        self.renderer = SceneRenderer(cfg, seed=seed)
        self.sample_rate = cfg.audio.sample_rate
        self.empty_lead_s = empty_lead_s
        self.scenario: Optional[Scenario] = None
        self.audio: Optional[np.ndarray] = None
        self._audio_pos = 0
        self._frame_idx = 0
        self._t0 = 0.0
        self._scenario_t0 = 0.0
        self.episode = 0
        self.finished = False
        self._new_scenario()

    @property
    def frame_size(self) -> tuple:
        return self.renderer.size

    def _new_scenario(self) -> None:
        spec = ScenarioSpec(**vars(self.spec_template)) if self.spec_template else ScenarioSpec()
        spec.seed = self.seed + self.episode
        self.scenario = generate_scenario(self.cfg, spec)
        self.audio = synthesize_audio(self.scenario, self.sample_rate, seed=spec.seed) if self.with_audio else None
        self._audio_pos = 0
        self._scenario_frames = 0

    def start(self) -> None:
        self._t0 = now() if self.realtime else 0.0
        self._scenario_t0 = self._t0 + self.empty_lead_s

    @property
    def current_time(self) -> float:
        """Current time on the source clock (seconds)."""
        if self.realtime:
            return now()
        return self._t0 + self._frame_idx / self.fps

    def scenario_time(self, t: float) -> float:
        return t - self._scenario_t0

    def read(self, timeout: float = 1.0) -> Optional[Frame]:
        if self.finished:
            return None
        t_target = self._t0 + self._frame_idx / self.fps
        if self.realtime:
            wait = t_target - now()
            if wait > 0:
                time.sleep(wait)
            else:   # skip frames if processing is too slow (like a real camera)
                self._frame_idx = int((now() - self._t0) * self.fps)
                t_target = self._t0 + self._frame_idx / self.fps
        ts = self.scenario_time(t_target)
        sc = self.scenario
        if ts > sc.t[-1]:
            if not self.loop:
                self.finished = True
                return None
            self.episode += 1
            self._new_scenario()
            self._scenario_t0 = t_target + self.empty_lead_s
            ts = self.scenario_time(t_target)
        if ts < 0:
            img = self.renderer.render(None, None)
        else:
            img = self.renderer.render_scenario(sc, ts)
        f = Frame(img, t_target, self._frame_idx)
        self._frame_idx += 1
        return f

    # ---------------------------------------------------------- audio side
    def drain(self) -> List[Tuple[np.ndarray, float]]:
        """Audio blocks recorded up to the current source time (microphone API)."""
        if self.audio is None:
            return []
        t_now = self.current_time if not self.realtime else now()
        ts = self.scenario_time(t_now)
        end = int(np.clip(ts * self.sample_rate, 0, len(self.audio)))
        out = []
        block = self.cfg.audio.block_size
        while self._audio_pos + block <= end:
            seg = self.audio[self._audio_pos:self._audio_pos + block]
            out.append((seg, self._scenario_t0 + self._audio_pos / self.sample_rate))
            self._audio_pos += block
        return out

    def ground_truth(self, t: float):
        ts = self.scenario_time(t)
        if ts < 0:
            return None
        g, d, a = self.scenario.at(ts)
        return {"glass": g, "die": d, "final": self.scenario.final_die, "hidden": ts >= self.scenario.hide_from}

    def stop(self) -> None:
        pass


class AudioFromWorld:
    """Adapter that exposes the simulator's audio track like a microphone."""

    def __init__(self, world: SimulatedWorld):
        self.world = world
        self.sample_rate = world.sample_rate
        self.name = "simulated microphone"

    def drain(self):
        return self.world.drain()

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass
