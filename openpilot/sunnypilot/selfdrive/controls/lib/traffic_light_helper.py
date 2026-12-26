"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.cereal import messaging, custom
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot import PARAMS_UPDATE_PERIOD
from openpilot.sunnypilot.selfdrive.selfdrived.events import EventsSP

NONE, RED = 0, 1

SWITCH_TIME = 0.3  # s, a new color has to last this long
HOLD_TIME = 1.0  # s, the car drops the light for a moment now and then
RED_TIME = 0.5  # s of red before an alert
MIN_SPEED = 3.0  # m/s
MAX_DISTANCE = 70.0  # m, further away it is often another light, seen for a moment
OVERSHOOT = 3.0  # m past the line at the current braking
MIN_DECEL_NEEDED = 1.2  # m/s^2, below this there is plenty of time to brake later
ALERT_TIME = 0.2  # s
JUMP = 10.0  # m, a bigger change than this is another line

# Red light stop. Our own stops as the first car at the line read 4 to 5 m.
STOP_DISTANCE = 4.0  # m
STOP_RED_TIME = 1.0  # s of red before braking
START_DECEL = 1.0  # m/s^2, leave the approach to the model until this much is needed
MAX_DECEL = 2.5  # m/s^2, a red that needs more is only warned about
MODEL_SLOWS = -0.2  # m/s^2, the model has to be slowing down too, so another lane's light doesn't brake the car
BRAKE_JERK = 2.0  # m/s^3


class TrafficLightHelper:
  """Shows the traffic light the car reports (CarStateSP) and warns when openpilot isn't braking enough to stop at the line.
  With RedLightStop it also brakes harder when the model is already slowing for a red light but would stop too far. It never
  speeds the car up: the reported light can belong to another lane."""

  def __init__(self):
    self._params = Params()
    self.frame = -1
    self._read_params()
    self.reset()

  def _read_params(self) -> None:
    self.enabled = self._params.get_bool("CarTrafficLight")
    self.stop_enabled = self.enabled and self._params.get_bool("RedLightStop")

  def reset(self) -> None:
    self.color = NONE
    self.distance = 0.0
    self.alert = False
    self._new_color = NONE
    self._new_color_time = 0.0
    self._lost_time = 0.0
    self._red_time = 0.0
    self._overshoot_time = 0.0
    self._alerted = False
    self._last_distance = -1.0
    self._reset_stop()
    self._stop_cancelled = False

  def _reset_stop(self) -> None:
    self.stopping = False
    self.should_stop = False
    self.accel: float | None = None

  def _update_light(self, color: int, distance: float, v_ego: float) -> None:
    self.distance = max(self.distance - v_ego * DT_MDL, 0.0)  # the car only reports it about twice a second
    if color == NONE:
      self._new_color_time = 0.0
      self._lost_time += DT_MDL
      self._last_distance = -1.0
      if self._lost_time > HOLD_TIME:
        self.color = NONE
    else:
      self._lost_time = 0.0
      if distance != self._last_distance:
        if abs(distance - self.distance) > JUMP:
          self._red_time = 0.0
        self.distance = distance
        self._last_distance = distance
      if color == self.color:
        self._new_color_time = 0.0
      else:
        self._new_color_time = self._new_color_time + DT_MDL if color == self._new_color else DT_MDL
        if self._new_color_time >= SWITCH_TIME:
          self.color = color
      self._new_color = color

    self._red_time = self._red_time + DT_MDL if self.color == RED else 0.0
    if self.color != RED:
      self._alerted = False
      self._stop_cancelled = False

  def _update_alert(self, v_ego: float, decel: float, allowed: bool) -> None:
    overshoots = v_ego ** 2 / (2 * max(decel, 0.1)) > self.distance + OVERSHOOT
    decel_needed = v_ego ** 2 / (2 * max(self.distance, 1.0))
    danger = allowed and self._red_time > RED_TIME and self._lost_time == 0.0 and v_ego > MIN_SPEED and \
             self.distance < MAX_DISTANCE and overshoots and decel_needed > MIN_DECEL_NEEDED
    self._overshoot_time = self._overshoot_time + DT_MDL if danger else 0.0
    self.alert = self._overshoot_time >= ALERT_TIME and not self._alerted
    self._alerted |= self.alert

  def _update_stop(self, v_ego: float, model_accel: float, plan_accel: float, engaged: bool, cancel: bool) -> None:
    self._stop_cancelled |= cancel
    if not self.stop_enabled or not engaged or self._stop_cancelled or self.color != RED:
      self._reset_stop()
      return

    decel = v_ego ** 2 / (2 * max(self.distance - STOP_DISTANCE, 0.5))
    if not self.stopping:
      self.stopping = self._red_time > STOP_RED_TIME and self._lost_time == 0.0 and self.distance < MAX_DISTANCE and \
                      v_ego > MIN_SPEED and model_accel < MODEL_SLOWS and START_DECEL < decel <= MAX_DECEL
      if not self.stopping:
        return
      self.accel = min(plan_accel, 0.0)  # from what the car is doing now

    assert self.accel is not None
    target = -min(decel, MAX_DECEL) if v_ego > 0.5 else -0.5
    self.accel = float(np.clip(target, self.accel - BRAKE_JERK * DT_MDL, self.accel + BRAKE_JERK * DT_MDL))
    self.should_stop = v_ego < 0.3

  def update(self, sm: messaging.SubMaster, events_sp: EventsSP, plan_accel: float = 0.0) -> None:
    self.frame += 1
    if self.frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self._read_params()
    if not self.enabled:
      self.reset()
      return

    CS, CS_SP = sm['carState'], sm['carStateSP']
    self._update_light(CS_SP.trafficLightColor, CS_SP.stopLineDistance, CS.vEgo)

    model_accel = sm['modelV2'].action.desiredAcceleration
    blinker = CS.leftBlinker or CS.rightBlinker
    self._update_stop(CS.vEgo, model_accel, plan_accel, sm['carControl'].longActive, CS.gasPressed or (blinker and not self.stopping))

    # whichever is braking harder: the car now, what the model asks for, or the stop
    decel = -min(CS.aEgo, model_accel, self.accel or 0.0)
    # with a blinker on the light is likely for another lane
    allowed = sm['carControl'].longActive and not (CS.gasPressed or CS.brakePressed or blinker)
    self._update_alert(CS.vEgo, decel, allowed)
    if self.alert:
      events_sp.add(custom.OnroadEventSP.EventName.redLightAhead)
