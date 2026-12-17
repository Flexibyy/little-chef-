"""Classical computer vision (OpenCV): calibration, glass tracking, optical flow, die detection."""
from .camera import CameraSource, Frame, FrameSource, list_cameras
from .dice_detector import DiceDetection, DiceDetector
from .glass_tracker import GlassObservation, GlassTracker
from .kalman import ConstantAccelerationKF
from .optical_flow import FlowResult, RimFlowEstimator

__all__ = ["CameraSource", "Frame", "FrameSource", "list_cameras", "DiceDetection", "DiceDetector",
           "GlassObservation", "GlassTracker", "ConstantAccelerationKF", "FlowResult", "RimFlowEstimator"]
