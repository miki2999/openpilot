"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.common.realtime import DT_CTRL, DT_MDL

MAX_SPEED = 9.0  # m/s, only turns at an intersection
MIN_CURVATURE = 0.05  # 1/m, a 20 m radius: it never asks for a wider turn than this
MIN_SHARE = 0.7  # of the model's turn, always left: the edge can be wrong
# The edge the model sees in a tight turn is rough: along the path the driver really took, 60 turns with no curb hit, a
# quarter of the time the car would have been on it. So only a turn that goes well over the edge is limited.
SPACE = -1.5  # m
SMOOTH_TIME = 0.5  # s
INWARD_TORQUE = 1.0  # Nm into the turn: the driver wants it
INWARD_HOLD = 0.3  # s without a break: a driver holding against the turn has swings of 0.1-0.2 s into it, up to 2.5 Nm
INWARD_TIME = 3.0  # s the turn is the driver's after that

EDGE_X = np.array([192.0 * (i / 32) ** 2 for i in range(20)])  # m, ModelConstants.X_IDXS
CAMERA_TO_REAR_AXLE = 1.9  # m, Model 3
WHEELBASE = 2.88  # m
HALF_WIDTH = 0.93  # m
LOOKAHEAD = 11.0  # m of driving
CURVATURES = np.linspace(0.05, 0.17, 25)


def _swept(curvatures: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
  """Where the car's right side goes at the rear axle and at the front wheels, in a turn of each curvature. x forward, y right"""
  heading = curvatures[:, None] * np.arange(0.0, LOOKAHEAD, 0.25)[None]
  x = np.sin(heading) / curvatures[:, None] - CAMERA_TO_REAR_AXLE
  y = (1.0 - np.cos(heading)) / curvatures[:, None]
  ahead = np.array([0.0, WHEELBASE])[:, None, None]
  xs = x + ahead * np.cos(heading) - HALF_WIDTH * np.sin(heading)
  ys = y + ahead * np.sin(heading) + HALF_WIDTH * np.cos(heading)
  return np.concatenate(list(xs), axis=1), np.concatenate(list(ys), axis=1)


class CurbGuard:
  """In a slow, tight right turn the model sometimes asks for much more steering than the road has, and pulls into the curb.
  This limits the turn to the tightest one that doesn't go well over the road edge the model itself sees. It only ever
  widens a right turn, never beyond a 20 m radius or 30 %."""

  def __init__(self):
    self.enabled = False
    self._x, self._y = _swept(CURVATURES)
    self._ahead = self._x > 0.0
    self._frame = -1
    self._limit: float | None = None
    self._inward_time = 0.0
    self._inward_left = 0.0

  def _tightest(self, edge_y) -> float:
    over = np.where(self._ahead, np.interp(self._x, EDGE_X, edge_y) - self._y, np.inf).min(axis=1) < SPACE
    return float(CURVATURES[max(int(np.argmax(over)) - 1, 0)] if over.any() else CURVATURES[-1])

  def update(self, lat_active: bool, v_ego: float, driver_torque: float, model, wanted: float) -> float:
    """Curvatures are positive to the right, driver_torque is positive to the left. Returns the curvature to steer"""
    if not self.enabled or not lat_active or v_ego > MAX_SPEED or wanted <= MIN_CURVATURE:
      self._limit = None
      self._inward_time = self._inward_left = 0.0
      return wanted

    self._inward_time = self._inward_time + DT_CTRL if driver_torque < -INWARD_TORQUE else 0.0
    if model.frameId != self._frame:
      self._frame = model.frameId
      self._inward_left = INWARD_TIME if self._inward_time > INWARD_HOLD else max(self._inward_left - DT_MDL, 0.0)
      edges = model.roadEdges
      if len(edges) == 2 and len(edges[1].y) >= len(EDGE_X):
        tightest = self._tightest(np.asarray(edges[1].y)[:len(EDGE_X)])
        self._limit = tightest if self._limit is None else self._limit + (tightest - self._limit) * DT_MDL / SMOOTH_TIME
      else:
        self._limit = None
    if self._limit is None or self._inward_left > 0.0:
      return wanted
    return min(wanted, max(self._limit, MIN_SHARE * wanted, MIN_CURVATURE))
