"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX
from openpilot.sunnypilot import PARAMS_UPDATE_PERIOD

GAP = [2.0, 8.0]  # m/s the car goes faster than the speed the driver has just set
DECEL = [0.5, 1.5]  # m/s^2, from openpilot's usual slowing to a lower set speed
REACHED = 0.5  # m/s


class ScrollSlowdown:
  """How hard the car may slow to a set speed the driver has just lowered. openpilot always takes 0.5 m/s^2: from 70 km/h
  scrolled down to 20 before a turn that's half a minute, and the driver has to brake. A big step down gets a real slowdown,
  which fades to the usual one as the car gets near the set speed."""

  def __init__(self):
    self._params = Params()
    self._frame = -1
    self.enabled = self._params.get_bool("ScrollSlowdown")
    self.reset()

  def reset(self) -> None:
    self.lowered = False
    self._set_kph: float | None = None

  def update(self, set_kph: float, v_ego: float, allowed: bool) -> float | None:
    """The lowest acceleration for the set speed, None for the usual one. allowed: engaged, and the driver isn't on the gas"""
    self._frame += 1
    if self._frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self.enabled = self._params.get_bool("ScrollSlowdown")
    if not self.enabled or not allowed or not 0.0 < set_kph <= V_CRUISE_MAX:
      self.reset()
      return None

    gap = v_ego - set_kph / 3.6
    if self._set_kph is not None and set_kph != self._set_kph:
      self.lowered = set_kph < self._set_kph
    self._set_kph = set_kph
    self.lowered = self.lowered and gap > REACHED
    return -float(np.interp(gap, GAP, DECEL)) if self.lowered else None
