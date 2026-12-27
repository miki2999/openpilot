"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.cereal import messaging
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot import PARAMS_UPDATE_PERIOD
from openpilot.sunnypilot.selfdrive.controls.lib.closer_following import short_gap

RED, YELLOW = 1, 3

MIN_SPEED = 8.0  # m/s, below this the model's launches and creeping are left alone
PACE_ACCEL = 0.6  # m/s^2, what the model's holding of its speed is lifted by, and the most it's lifted to
MODEL_GATE = [-0.4, -0.15]  # m/s^2 the model asks for: a real slowdown gets nothing, holding the speed all of it
PLAN_GATE = [-1.0, -0.2]  # m/s the model's next 10 s are faster than now: nothing once it plans to slow down


class OpenRoadPace:
  """The model often holds a speed well below the set one on a clear road. Lifts its acceleration while it's only holding
  its speed, so the set speed and the car ahead decide. Goes away at once when the model slows down or plans to."""

  def __init__(self):
    self._params = Params()
    self.frame = -1
    self.enabled = self._params.get_bool("OpenRoadPace")
    self.plan_filter = FirstOrderFilter(0.0, 0.3, DT_MDL, initialized=False)
    self.gate_filter = FirstOrderFilter(0.0, 1.0, DT_MDL)

  def reset(self) -> None:
    self.plan_filter.initialized = False
    self.gate_filter.x = 0.0

  def _gate(self, sm: messaging.SubMaster, model_accel: float, curve_offset: float, light: int) -> float:
    CS, model = sm['carState'], sm['modelV2']
    if not len(model.position.x):
      return 0.0
    self.plan_filter.update(model.position.x[-1] / model.position.t[-1] - CS.vEgo)
    if CS.vEgo < MIN_SPEED or curve_offset != 0.0 or light in (RED, YELLOW) or model.action.shouldStop or CS.leftBlinker or CS.rightBlinker or \
       short_gap(CS.vEgo, sm['radarState'].leadOne):
      return 0.0
    return float(np.interp(model_accel, MODEL_GATE, [0.0, 1.0]) * np.interp(self.plan_filter.x, PLAN_GATE, [0.0, 1.0]))

  def update(self, sm: messaging.SubMaster, accel: float, curve_offset: float, light: int) -> float:
    """accel: the model's acceleration with everything already added to it"""
    self.frame += 1
    if self.frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self.enabled = self._params.get_bool("OpenRoadPace")
    if not self.enabled:
      self.reset()
      return accel

    gate = self._gate(sm, sm['modelV2'].action.desiredAcceleration, curve_offset, light)
    self.gate_filter.x = min(self.gate_filter.x, gate)  # drop at once
    self.gate_filter.update(gate)  # come back over a second
    return max(accel, min(accel + PACE_ACCEL * self.gate_filter.x, PACE_ACCEL))
