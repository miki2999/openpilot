"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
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


class TrafficLightHelper:
  """Shows the traffic light the car reports (CarStateSP) and warns when openpilot isn't braking enough to stop at the line.
  Never changes the plan: the reported light can belong to another lane."""

  def __init__(self):
    self._params = Params()
    self.frame = -1
    self.enabled = self._params.get_bool("CarTrafficLight")
    self.reset()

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

  def _update_light(self, color: int, distance: float, v_ego: float) -> None:
    if color == NONE:
      self._new_color_time = 0.0
      self._lost_time += DT_MDL
      self.distance = max(self.distance - v_ego * DT_MDL, 0.0)
      if self._lost_time > HOLD_TIME:
        self.color = NONE
    else:
      self._lost_time = 0.0
      self.distance = distance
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

  def _update_alert(self, v_ego: float, decel: float, allowed: bool) -> None:
    overshoots = v_ego ** 2 / (2 * max(decel, 0.1)) > self.distance + OVERSHOOT
    decel_needed = v_ego ** 2 / (2 * max(self.distance, 1.0))
    danger = allowed and self._red_time > RED_TIME and self._lost_time == 0.0 and v_ego > MIN_SPEED and \
             self.distance < MAX_DISTANCE and overshoots and decel_needed > MIN_DECEL_NEEDED
    self._overshoot_time = self._overshoot_time + DT_MDL if danger else 0.0
    self.alert = self._overshoot_time >= ALERT_TIME and not self._alerted
    self._alerted |= self.alert

  def update(self, sm: messaging.SubMaster, events_sp: EventsSP) -> None:
    self.frame += 1
    if self.frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self.enabled = self._params.get_bool("CarTrafficLight")
    if not self.enabled:
      self.reset()
      return

    CS, CS_SP = sm['carState'], sm['carStateSP']
    self._update_light(CS_SP.trafficLightColor, CS_SP.stopLineDistance, CS.vEgo)

    # whichever is braking harder: the car now, or what the model asks for
    decel = -min(CS.aEgo, sm['modelV2'].action.desiredAcceleration)
    # with a blinker on the light is likely for another lane
    allowed = sm['carControl'].longActive and not (CS.gasPressed or CS.brakePressed or CS.leftBlinker or CS.rightBlinker)
    self._update_alert(CS.vEgo, decel, allowed)
    if self.alert:
      events_sp.add(custom.OnroadEventSP.EventName.redLightAhead)
