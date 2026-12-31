"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.cereal import custom

from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot.selfdrive.controls.lib.green_trust import GREEN_TIME, GreenTrust

TurnDirection = custom.ModelDataV2SP.TurnDirection

LANE_CHANGE_SPEED_MIN = 20 * CV.MPH_TO_MS

NONE, RED, GREEN, YELLOW = 0, 1, 2, 3  # the light the car reports, CarStateSP.trafficLightColor
RED_HOLD_DISTANCE = 40.0  # m the car reports to the line, further away it is the next junction's
RED_HOLD_START_ANGLE = 30.0  # deg of steering wheel, a light first seen with more, on the move, belongs to the road the car turns into
RED_HOLD_MAX_ANGLE = 90.0  # deg, from here on the car is in the turn
RED_HOLD_START_TIME = 0.3  # s of red or yellow before it counts
RED_HOLD_LOST_TIME = 1.0  # s, the car drops the light for a moment now and then
RED_HOLD_GAS_TIME = 1.5  # s of gas, longer means the driver goes, and doesn't just move up to the line


class RedLightHold:
  """Whether a turn desire has to wait for the light. Told to turn, the model takes a red light for the start of its turn and
  drives off. With CarTrafficLight on, a turn desire waits while the car reports red or yellow close ahead, and goes out
  when that changes. Not once the car is in the turn or the driver drives on, and a yellow only keeps one from starting."""

  def __init__(self):
    self.params = Params()
    self.param_read_counter = 0
    self.enabled = False
    self.active = False
    self._red_time = 0.0
    self._change_time = 0.0
    self._gas_time = 0.0
    self._driver_goes = False
    self._green_trust = GreenTrust()

  def update(self, light: tuple[int, float], carstate, turn_desire_out: bool) -> None:
    if self.param_read_counter % 50 == 0:
      self.enabled = self.params.get_bool("CarTrafficLight")
    self.param_read_counter += 1

    color, distance = light
    self._green_trust.update(color, carstate.vEgo)
    red = color in (RED, YELLOW) and distance < RED_HOLD_DISTANCE
    self._red_time = self._red_time + DT_MDL if red else 0.0
    if not self.enabled or (not red and not self.active):
      self.active = self._driver_goes = False
      self._change_time = self._gas_time = 0.0
      return

    moving = carstate.vEgo > 0.3
    angle = abs(carstate.steeringAngleDeg)
    self._gas_time = self._gas_time + DT_MDL if carstate.gasPressed and moving else 0.0
    self._driver_goes |= self._gas_time > RED_HOLD_GAS_TIME
    if not moving:
      self._driver_goes = False
    if (moving and angle > RED_HOLD_MAX_ANGLE) or self._driver_goes:
      self.active = False
      self._change_time = 0.0
    elif self.active:
      self._change_time = 0.0 if red else self._change_time + DT_MDL
      needed = RED_HOLD_LOST_TIME if color == NONE else self._green_trust.green_time if color == GREEN else GREEN_TIME
      self.active = self._change_time < needed
    elif self._red_time >= RED_HOLD_START_TIME:
      self.active = (color == RED or not turn_desire_out) and not (moving and angle > RED_HOLD_START_ANGLE)


class LaneTurnController:
  def __init__(self, desire_helper):
    self.DH = desire_helper
    self.turn_direction = TurnDirection.none
    self.params = Params()
    self.lane_turn_value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.param_read_counter = 0
    self.enabled = self.params.get_bool("LaneTurnDesire")

  def read_params(self):
    self.enabled = self.params.get_bool("LaneTurnDesire")
    value = float(self.params.get("LaneTurnValue", return_default=True)) * CV.MPH_TO_MS
    self.lane_turn_value = min(float(LANE_CHANGE_SPEED_MIN), value)

  def update_params(self) -> None:
    if self.param_read_counter % 50 == 0:
      self.read_params()
    self.param_read_counter += 1

  def update_lane_turn(self, blindspot_left: bool, blindspot_right: bool, left_blinker: bool, right_blinker: bool, v_ego: float) -> None:
    if left_blinker and not right_blinker and v_ego < self.lane_turn_value and not blindspot_left:
      self.turn_direction = TurnDirection.turnLeft
    elif right_blinker and not left_blinker and v_ego < self.lane_turn_value and not blindspot_right:
      self.turn_direction = TurnDirection.turnRight
    else:
      self.turn_direction = TurnDirection.none

  def get_turn_direction(self):
    if not self.enabled:
      return TurnDirection.none
    return self.turn_direction
