#!/usr/bin/env python3
"""Offline Dice Tracking & Prediction System - entry point.

Examples::

    python main.py                       # live camera + microphone (auto detection)
    python main.py --simulate            # demo with synthetic camera/microphone and ground truth
    python main.py --calibrate           # (re)calibrate the play surface before starting
    python main.py --list-devices        # show cameras and microphones
    python main.py --benchmark 10        # accuracy benchmark on 10 simulated scenarios
    python main.py --simulate --headless 600 --screenshot ui.png
    python main.py --set physics.mu_table=0.4 --set glass.inner_radius_mm=40

Everything runs locally; no network access, no AI/ML models.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from dicetrack.config import AppConfig  # noqa: E402


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Offline Dice Tracking & Prediction System")
    ap.add_argument("--config", default=str(ROOT / "config" / "default.json"), help="JSON configuration file")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="override a configuration value, e.g. physics.mu_table=0.3")
    ap.add_argument("--simulate", action="store_true", help="use the built-in simulator instead of hardware")
    ap.add_argument("--seed", type=int, default=0, help="seed of the simulated scenarios")
    ap.add_argument("--camera", type=int, default=None, help="camera index (default: auto)")
    ap.add_argument("--mic", type=int, default=None, help="microphone device index (default: auto)")
    ap.add_argument("--no-audio", action="store_true", help="disable audio analysis")
    ap.add_argument("--calibrate", action="store_true", help="run the interactive calibration first")
    ap.add_argument("--list-devices", action="store_true", help="list cameras and microphones and exit")
    ap.add_argument("--headless", type=int, default=0, metavar="N", help="process N frames without a window")
    ap.add_argument("--screenshot", default=None, help="headless: save the UI image to this file")
    ap.add_argument("--benchmark", type=int, default=0, metavar="N", help="run N simulated scenarios and report errors")
    return ap.parse_args(argv)


def list_devices(cfg: AppConfig) -> None:
    from dicetrack.audio.stream import list_input_devices, sd
    from dicetrack.vision.camera import list_cameras
    cams = list_cameras(cfg.camera.max_probe_index)
    print("Kameras:", cams if cams else "keine gefunden")
    if sd is None:
        print("Mikrofone: sounddevice/PortAudio nicht installiert")
    else:
        mics = list_input_devices()
        print("Mikrofone:")
        for i, name in mics:
            print(f"  [{i}] {name}")
        if not mics:
            print("  keine gefunden")


def main(argv=None) -> int:
    args = parse_args(argv)
    cfg = AppConfig.load(args.config)
    cfg.apply_overrides(args.set)
    if args.camera is not None:
        cfg.camera.device_index = args.camera
    if args.mic is not None:
        cfg.audio.device_index = args.mic
    if args.no_audio:
        cfg.audio.enabled = False
    if not Path(cfg.calibration_file).is_absolute():
        cfg.calibration_file = str(ROOT / cfg.calibration_file)

    if args.list_devices:
        list_devices(cfg)
        return 0

    if args.benchmark:
        from dicetrack.simulation.benchmark import run_benchmark
        run_benchmark(cfg, args.benchmark, start_seed=100 + args.seed, use_audio=cfg.audio.enabled)
        return 0

    from dicetrack.calibration import SurfaceCalibration
    from dicetrack.ui import DiceApp, run_headless, run_calibration

    audio = None
    truth = None
    if args.simulate:
        from dicetrack.simulation import AudioFromWorld, SimulatedWorld
        from dicetrack.simulation.benchmark import calibrate_world
        realtime = args.headless == 0
        source = SimulatedWorld(cfg, seed=args.seed, fps=60, realtime=realtime, loop=True,
                                with_audio=cfg.audio.enabled)
        calib = calibrate_world(cfg, source)
        audio = AudioFromWorld(source) if cfg.audio.enabled else None
        truth = source
        print(f"Simulator aktiv (Seed {args.seed}); automatische Kalibrierung, Reprojektionsfehler "
              f"{calib.reprojection_error():.2f} px")
    else:
        from dicetrack.vision.camera import CameraSource
        source = CameraSource(cfg.camera)
        print(f"Kamera: {source.name} {source.frame_size}")
        if cfg.audio.enabled:
            try:
                from dicetrack.audio.stream import MicrophoneSource
                audio = MicrophoneSource(cfg.audio)
                print(f"Mikrofon: [{audio.device}] {audio.name} @ {audio.sample_rate} Hz")
            except Exception as exc:
                print(f"Audio deaktiviert: {exc}")
                audio = None
        calib = None if args.calibrate else SurfaceCalibration.load(cfg.calibration_file)

    source.start()
    if audio is not None:
        audio.start()
    try:
        if calib is None:
            if args.headless:
                f = None
                while f is None:
                    f = source.read()
                print("Keine Kalibrierung gefunden - verwende das ganze Bild als Spielflaeche.")
                calib = SurfaceCalibration.full_frame((f.image.shape[1], f.image.shape[0]), cfg.surface.width_mm,
                                                      cfg.surface.height_mm, cfg.surface.px_per_mm)
            else:
                calib = run_calibration(source, cfg, cfg.ui.window_name)
                if calib is None:
                    print("Kalibrierung abgebrochen.")
                    return 1
                calib.save(cfg.calibration_file)
                print(f"Kalibrierung gespeichert: {cfg.calibration_file}")

        if args.headless:
            summary = run_headless(cfg, source, calib, audio, args.headless, truth, args.screenshot)
            print(json.dumps(summary, indent=2))
        else:
            DiceApp(cfg, source, calib, audio, args.config, truth).run()
    finally:
        source.stop()
        if audio is not None:
            audio.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
