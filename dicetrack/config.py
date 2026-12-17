"""Central configuration of the Dice Tracking & Prediction System.

All parameters are plain dataclasses so that they can be edited in code,
loaded from / saved to JSON (``config/default.json``) and overridden from the
command line.  Units used throughout the project:

* lengths in millimetres (mm)
* time in seconds (s)
* velocities in mm/s, accelerations in mm/s^2
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------
@dataclass
class CameraConfig:
    device_index: int = -1            # -1 = automatic detection
    width: int = 1280
    height: int = 720
    fps: int = 60
    max_probe_index: int = 6           # how many indices are probed during auto detection


@dataclass
class AudioConfig:
    enabled: bool = True
    device_index: int = -1            # -1 = automatic detection
    sample_rate: int = 44100
    block_size: int = 256             # samples per callback block
    fft_size: int = 1024              # analysis window
    hop_size: int = 256               # analysis hop
    buffer_seconds: float = 4.0       # ring buffer length
    latency_offset_s: float = 0.0     # extra constant offset audio -> video clock
    # transient detection
    onset_threshold: float = 3.5      # spectral flux / adaptive median ratio
    min_onset_interval_s: float = 0.04
    min_peak_dbfs: float = -45.0
    # rule based classification (frequency/amplitude)
    glass_centroid_hz: float = 3000.0      # impacts on glass are bright (high centroid)
    table_centroid_hz: float = 1200.0      # die hitting the table is lower
    glass_hf_ratio: float = 0.35           # energy share above 4 kHz for glass impacts
    slide_crest_max: float = 5.5           # continuous noise has small crest factor


@dataclass
class SurfaceConfig:
    width_mm: float = 400.0           # size of the calibrated play surface
    height_mm: float = 300.0
    px_per_mm: float = 1.5            # resolution of the rectified top-down image


@dataclass
class GlassConfig:
    inner_radius_mm: float = 36.0     # inner radius of the glass rim touching the table
    outer_radius_mm: float = 39.0     # outer radius (used for visual detection)
    detection_method: str = "hough"   # "hough", "marker", "auto" (marker first, then hough)
    radius_tolerance: float = 0.15    # +-15 % radius search band for Hough
    hough_param1: float = 90.0
    hough_param2: float = 22.0
    marker_hsv_low: Tuple[int, int, int] = (140, 90, 80)    # optional colour sticker on glass base (magenta)
    marker_hsv_high: Tuple[int, int, int] = (170, 255, 255)
    marker_min_diameter_mm: float = 6.0
    marker_max_diameter_mm: float = 40.0
    roi_margin_mm: float = 60.0       # search window around the Kalman prediction
    max_lost_frames: int = 15
    process_noise: float = 2.0e8      # Kalman white-jerk spectral density ((mm/s^3)^2 * s)
    gate_chi2: float = 25.0           # Mahalanobis validation gate for rim detections
    measurement_noise_mm: float = 1.5
    flow_velocity_noise: float = 60.0 # mm/s std of optical flow velocity measurement
    moving_speed_mm_s: float = 15.0   # above this the glass is considered moving


@dataclass
class DiceConfig:
    edge_mm: float = 16.0
    detection_method: str = "background"   # "background", "color"
    hsv_low: Tuple[int, int, int] = (0, 0, 170)        # default: white die
    hsv_high: Tuple[int, int, int] = (180, 60, 255)
    bg_diff_threshold: int = 35
    min_area_factor: float = 0.45      # relative to edge^2
    max_area_factor: float = 2.2
    max_aspect: float = 1.6
    min_solidity: float = 0.75
    measurement_noise_mm: float = 2.5


@dataclass
class PhysicsConfig:
    """Nominal physical parameters and their Monte-Carlo spread (std-dev)."""
    gravity: float = 9810.0            # mm/s^2
    mass_g: float = 4.5                # mass of a 16 mm die (only for impulse reports)
    mu_table: float = 0.32             # sliding friction die/table
    mu_table_std: float = 0.07
    mu_tumble_extra: float = 0.25      # extra dissipation while the die tumbles (fast)
    tumble_speed: float = 250.0        # mm/s above which tumbling is assumed
    restitution_wall: float = 0.35     # coefficient of restitution die/glass
    restitution_wall_std: float = 0.12
    mu_wall: float = 0.25              # tangential friction die/glass
    mu_wall_std: float = 0.08
    viscous_damping: float = 0.4       # 1/s, linear air/micro-slip damping
    rest_speed: float = 6.0            # mm/s below which the die snaps to rest
    radius_min_factor: float = 0.5     # effective collision radius relative to edge (face)
    radius_max_factor: float = 0.62    # (corner half-diagonal ~0.707, but corners rarely lead)
    substep_s: float = 0.002           # integration step
    random_accel: float = 400.0        # mm/s^2 stochastic forcing (unmodelled tumbling)


@dataclass
class PredictionConfig:
    num_particles: int = 400
    rollout_particles: int = 250
    rollout_rate_hz: float = 12.0
    rollout_max_time_s: float = 2.5
    rollout_substep_s: float = 0.004
    glass_stop_decel: float = 2500.0   # mm/s^2 assumed deceleration of the glass when extrapolating
    glass_stop_decel_std: float = 900.0
    resample_ess_ratio: float = 0.5
    param_jitter: float = 0.02
    init_position_std_mm: float = 3.0
    audio_window_s: float = 0.035       # matching window audio impact <-> simulated collision
    audio_hit_likelihood: float = 1.0
    audio_miss_likelihood: float = 0.35
    audible_impact_speed: float = 120.0 # mm/s relative normal speed considered audible
    silent_penalty: float = 0.7         # likelihood for loud simulated impacts without audio event
    confidence_radius_mm: float = 8.0
    histogram_cell_mm: float = 2.0
    num_display_trajectories: int = 12


@dataclass
class UIConfig:
    window_name: str = "Dice Tracking & Prediction"
    board_height_px: int = 540
    show_flow: bool = True
    show_particles: bool = True


@dataclass
class AppConfig:
    camera: CameraConfig = field(default_factory=CameraConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    surface: SurfaceConfig = field(default_factory=SurfaceConfig)
    glass: GlassConfig = field(default_factory=GlassConfig)
    dice: DiceConfig = field(default_factory=DiceConfig)
    physics: PhysicsConfig = field(default_factory=PhysicsConfig)
    prediction: PredictionConfig = field(default_factory=PredictionConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    calibration_file: str = "config/calibration.json"
    random_seed: Optional[int] = None

    # ---------------------------------------------------------------- IO
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path | None) -> "AppConfig":
        cfg = cls()
        if path is None:
            return cfg
        path = Path(path)
        if not path.exists():
            return cfg
        data = json.loads(path.read_text(encoding="utf-8"))
        _update_dataclass(cfg, data)
        return cfg

    def apply_overrides(self, overrides: List[str]) -> None:
        """Apply ``section.key=value`` overrides (values parsed as JSON if possible)."""
        for item in overrides:
            if "=" not in item:
                raise ValueError(f"Override '{item}' must have the form section.key=value")
            key, raw = item.split("=", 1)
            try:
                value = json.loads(raw)
            except json.JSONDecodeError:
                value = raw
            target: Any = self
            parts = key.strip().split(".")
            for p in parts[:-1]:
                target = getattr(target, p)
            if not hasattr(target, parts[-1]):
                raise KeyError(f"Unknown configuration key '{key}'")
            current = getattr(target, parts[-1])
            if isinstance(current, tuple) and isinstance(value, list):
                value = tuple(value)
            elif isinstance(current, float) and isinstance(value, int):
                value = float(value)
            setattr(target, parts[-1], value)


def _update_dataclass(obj: Any, data: Dict[str, Any]) -> None:
    for f in fields(obj):
        if f.name not in data:
            continue
        current = getattr(obj, f.name)
        value = data[f.name]
        if is_dataclass(current) and isinstance(value, dict):
            _update_dataclass(current, value)
        elif isinstance(current, tuple) and isinstance(value, list):
            setattr(obj, f.name, tuple(value))
        else:
            setattr(obj, f.name, value)
