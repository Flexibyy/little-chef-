"""Audio input and classical DSP analysis (FFT, transients, rule based classification)."""
from .analyzer import AudioAnalyzer, AudioEvent
from .stream import MicrophoneSource, auto_select_device, list_input_devices

__all__ = ["AudioAnalyzer", "AudioEvent", "MicrophoneSource", "auto_select_device", "list_input_devices"]
