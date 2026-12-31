"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math

from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_CTRL
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.common import Mode

PARAMS_UPDATE_FRAMES = int(3.0 / DT_CTRL)

MIN_SPEED_KPH = 30.0  # a set speed below this isn't worth remembering
RESUME_BELOW_KPH = 20.0  # only after a stop, or almost one: faster, the driver may want the current speed
CAR_SET_MARGIN_KPH = 16.0  # the car set its own speed to about the current one, 15 km/h from a stop
MAX_TIME = 240.0  # s, longer than a red light
MAX_DISTANCE = 200.0  # m driven by the driver since
MAX_TURN = math.radians(35)  # another road by now


class SetSpeedMemory:
  """Tesla sets the cruise speed to the current speed whenever cruise is engaged, so 15 km/h after braking for a red light.
  With SetSpeedMemory the speed set before the stop is used instead, only when engaging again shortly after, on the same
  road and under the same speed limit, and never above that limit. Lowering the car's set speed after that lowers the
  remembered one as much, raising it does nothing until it's above the remembered one."""

  def __init__(self, CP):
    self._params = Params()
    self.steer_to_yaw = 1.0 / (CP.steerRatio * CP.wheelbase) if CP.steerRatio * CP.wheelbase > 0.0 else 0.0
    self.supported = CP.brand == "tesla" and CP.openpilotLongitudinalControl
    self.frame = 0
    self.enabled = False
    self.engaged = False
    self.remembered = 0.0
    self.limit = 0.0
    self.base: float | None = None  # the car's set speed at the engage, while the remembered speed is used
    self.speed = 0.0
    self._start_trip()

  def _start_trip(self) -> None:
    self.time = self.distance = self.turn = 0.0

  @property
  def active(self) -> bool:
    return self.base is not None

  def _target(self, limit: float) -> float:
    """What was set before, but not above the limit: the road before the stop may have been a faster one"""
    limit = limit if limit > 0.0 else self.limit
    return min(self.remembered, limit * CV.MS_TO_KPH) if limit > 0.0 else self.remembered

  def _fits(self, v_ego_kph: float, car_set_kph: float, limit: float) -> bool:
    return self.remembered >= MIN_SPEED_KPH and v_ego_kph < RESUME_BELOW_KPH and self._target(limit) > car_set_kph + 1.0 and \
           car_set_kph < max(v_ego_kph, 0.0) + CAR_SET_MARGIN_KPH and self.time < MAX_TIME and self.distance < MAX_DISTANCE and \
           abs(self.turn) < MAX_TURN and not 0.0 < limit < self.limit

  def update(self, CS, limit: float, set_kph: float) -> float:
    """The set speed to use, in km/h. limit is the speed limit the car reads, 0 when it doesn't."""
    if self.frame % PARAMS_UPDATE_FRAMES == 0:
      self.enabled = self.supported and self._params.get_bool("SetSpeedMemory") and \
                     self._params.get("SpeedLimitMode", return_default=True) != Mode.assist
    self.frame += 1

    engaged = CS.cruiseState.enabled
    if not self.enabled or set_kph <= 0.0:
      self.engaged, self.base, self.remembered = engaged, None, 0.0
      return set_kph

    if engaged:
      if not self.engaged and self._fits(CS.vEgo * CV.MS_TO_KPH, set_kph, limit):
        self.base = set_kph
        self.speed = self._target(limit)
      if self.base is not None:
        self.speed -= max(self.base - set_kph, 0.0)  # only down: never faster than the driver has set, before the stop or now
        self.base = set_kph
        if set_kph >= self.speed:  # caught up
          self.base = None
      self.remembered = self.speed if self.base is not None else set_kph
      if limit > 0.0:
        self.limit = limit
      self._start_trip()
    else:
      self.base = None
      self.time += DT_CTRL
      self.distance += max(CS.vEgo, 0.0) * DT_CTRL
      self.turn += CS.vEgo * math.radians(CS.steeringAngleDeg) * self.steer_to_yaw * DT_CTRL

    self.engaged = engaged
    return self.speed if self.base is not None else set_kph
