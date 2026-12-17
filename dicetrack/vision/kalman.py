"""Constant-acceleration Kalman filter for the glass centre (2-D).

State ``x = [px, py, vx, vy, ax, ay]``.  The process model is a discrete white
noise jerk model (piecewise constant jerk), which yields smooth estimates of
velocity *and* acceleration - the inputs of the physics simulation.

Two measurement types are fused:

* position of the detected rim / marker (``H = [I 0 0]``)
* velocity from the optical flow of the glass texture (``H = [0 I 0]``)
"""
from __future__ import annotations


import numpy as np


class ConstantAccelerationKF:
    def __init__(self, jerk_noise: float = 4.0e5):
        self.q = float(jerk_noise)
        self.x = np.zeros(6)
        self.P = np.eye(6) * 1e6
        self.initialized = False

    def init(self, pos: np.ndarray, pos_std: float = 2.0) -> None:
        self.x[:] = 0.0
        self.x[:2] = pos
        self.P = np.diag([pos_std ** 2] * 2 + [200.0 ** 2] * 2 + [3000.0 ** 2] * 2)
        self.initialized = True

    @staticmethod
    def _F(dt: float) -> np.ndarray:
        F = np.eye(6)
        F[0, 2] = F[1, 3] = dt
        F[2, 4] = F[3, 5] = dt
        F[0, 4] = F[1, 5] = 0.5 * dt * dt
        return F

    def _Q(self, dt: float) -> np.ndarray:
        # discrete white-noise jerk, 1-D block then expanded to x/y
        q1 = np.array([
            [dt ** 5 / 20, dt ** 4 / 8, dt ** 3 / 6],
            [dt ** 4 / 8, dt ** 3 / 3, dt ** 2 / 2],
            [dt ** 3 / 6, dt ** 2 / 2, dt],
        ]) * self.q
        Q = np.zeros((6, 6))
        for i in range(3):
            for j in range(3):
                Q[2 * i, 2 * j] = q1[i, j]
                Q[2 * i + 1, 2 * j + 1] = q1[i, j]
        return Q

    def predict(self, dt: float) -> None:
        if not self.initialized or dt <= 0:
            return
        F = self._F(dt)
        self.x = F @ self.x
        self.P = F @ self.P @ F.T + self._Q(dt)

    def _update(self, z: np.ndarray, H: np.ndarray, R: np.ndarray) -> float:
        y = z - H @ self.x
        S = H @ self.P @ H.T + R
        K = self.P @ H.T @ np.linalg.inv(S)
        self.x = self.x + K @ y
        I_KH = np.eye(6) - K @ H
        self.P = I_KH @ self.P @ I_KH.T + K @ R @ K.T   # Joseph form (numerically stable)
        return float(y @ np.linalg.solve(S, y))         # Mahalanobis distance^2

    def update_position(self, z: np.ndarray, std: float) -> float:
        H = np.zeros((2, 6))
        H[0, 0] = H[1, 1] = 1.0
        return self._update(np.asarray(z, float), H, np.eye(2) * std ** 2)

    def update_velocity(self, z: np.ndarray, std: float) -> float:
        H = np.zeros((2, 6))
        H[0, 2] = H[1, 3] = 1.0
        return self._update(np.asarray(z, float), H, np.eye(2) * std ** 2)

    def gate(self, z: np.ndarray, std: float) -> float:
        """Mahalanobis distance^2 of a position measurement without updating."""
        H = np.zeros((2, 6))
        H[0, 0] = H[1, 1] = 1.0
        y = np.asarray(z, float) - H @ self.x
        S = H @ self.P @ H.T + np.eye(2) * std ** 2
        return float(y @ np.linalg.solve(S, y))

    @property
    def pos(self) -> np.ndarray:
        return self.x[:2].copy()

    @property
    def vel(self) -> np.ndarray:
        return self.x[2:4].copy()

    @property
    def acc(self) -> np.ndarray:
        return self.x[4:6].copy()

    def position_std(self) -> float:
        return float(np.sqrt(0.5 * (self.P[0, 0] + self.P[1, 1])))
