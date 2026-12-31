"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math

import numpy as np

from opendbc.car.interfaces import ACCEL_MAX
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot import PARAMS_UPDATE_PERIOD

# openpilot steers up to 3 m/s^2 of side force. All the turns it made with less, it made whole, and the ones with more, wide.
LAT_ACCEL = 2.1  # m/s^2
MAX_SPEED = 12.5  # m/s, faster curves are upstream's
MIN_SPEED = 3.0  # m/s
MIN_CURVATURE = 0.012  # 1/m
MAX_CURVATURE = 0.07  # 1/m, a corner onto another street
LEAD_TIME = 1.0  # s, the turn tightens by then as fast as it does now
RATE_TIME = 0.7  # s, smoothing
MAX_DECEL = 1.0  # m/s^2
JERK = 1.0  # m/s^3
GAIN = 0.7  # 1/s


class TightTurnSpeed:
  """An acceleration limit in a tight, slow turn, so the car is slow enough to steer all of it. The driving model speeds up
  into turns from a light, to where the turn needs more side force than openpilot may steer, and the car goes wide."""

  def __init__(self):
    self._params = Params()
    self._frame = -1
    self.enabled = self._params.get_bool("TightTurnSpeed")
    self.a_target = 0.0
    self.reset()

  def reset(self) -> None:
    self.active = False
    self._curvature: float | None = None
    self._rate = 0.0

  def update(self, curvature: float, v_ego: float, a_prev: float, allowed: bool) -> None:
    self._frame += 1
    if self._frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self.enabled = self._params.get_bool("TightTurnSpeed")
    if not self.enabled or not allowed:
      self.reset()
      return

    k = abs(curvature)
    if self._curvature is not None:
      self._rate += ((k - self._curvature) / DT_MDL - self._rate) * DT_MDL / RATE_TIME
    self._curvature = k
    ahead = min(k + max(self._rate, 0.0) * LEAD_TIME, MAX_CURVATURE)
    self.active = v_ego < MAX_SPEED and ahead > MIN_CURVATURE
    if self.active:
      limit = max(math.sqrt(LAT_ACCEL / ahead), MIN_SPEED)
      self.a_target = max(float(np.clip(GAIN * (limit - v_ego), -MAX_DECEL, ACCEL_MAX)), a_prev - JERK * DT_MDL)
