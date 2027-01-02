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
from openpilot.sunnypilot.selfdrive.controls.lib.green_trust import GreenTrust
from openpilot.sunnypilot.selfdrive.selfdrived.events import EventsSP

NONE, RED, GREEN, YELLOW = 0, 1, 2, 3

SWITCH_TIME = 0.3  # s, a new color has to last this long
HOLD_TIME = 1.0  # s, the car drops the light for a moment now and then
RED_TIME = 0.5  # s of red before an alert
MIN_SPEED = 3.0  # m/s
MAX_DISTANCE = 70.0  # m, further away it is often another light, seen for a moment
OVERSHOOT = 3.0  # m past the line at the current braking
MIN_DECEL_NEEDED = 1.2  # m/s^2, below this there is plenty of time to brake later
ALERT_TIME = 0.2  # s
JUMP = 10.0  # m, a bigger change than this is another line
LINE_OFFSET = 3.0  # m the car reports beyond the distance from the front bumper to the line, measured on video of three stops
LEAD_KEEPS_GOING = 2.0  # m/s, a car ahead before the line that isn't this much slower is driving through, so the light isn't ours

# Red light stop. The driver's own stops as the first car at the line, 21 of them, read 4 m most of the time, so 1 m from
# the bumper.
STOP_DISTANCE = 4.0  # m
STOP_RED_TIME = 1.0  # s of red before braking
START_DECEL = 1.0  # m/s^2, leave the approach to the model until this much is needed
MAX_DECEL = 2.5  # m/s^2, a red that needs more is only warned about
HOLD_MAX_DECEL = 3.0  # m/s^2, a stop that already started may need a bit more on the way
YELLOW_TIME = 0.3  # s of yellow before braking
YELLOW_MAX_DECEL = 2.0  # m/s^2, a yellow that needs more is driven through if there is time for that, or left to the model
# A yellow the car can't pass in time has to be stopped at, also with a firm braking. On 1.1.2027 a yellow came up 71 m away
# at 66 km/h: 2.5 m/s^2 to stop, 3.9 s to the line. The car drove on and the driver braked with 5.0 for the red.
YELLOW_LENGTH = 3.0  # s, in Israel
YELLOW_SEEN_LATE = 0.4  # s: the car reports the light about twice a second, and a new color has to last SWITCH_TIME
YELLOW_FIRM_DECEL = 3.2  # m/s^2 to start such a stop; more is too late, and left to the model
FIRM_HOLD_DECEL = 3.8  # m/s^2 on the way, for the time the braking takes to build up
FIRM_JERK = 4.0  # m/s^3
YELLOW_MAX_DISTANCE = 200.0  # m
MODEL_SLOWS = -0.2  # m/s^2, the model has to be slowing down too, so another lane's light doesn't brake the car
BRAKE_JERK = 2.0  # m/s^3

# Closer stop: the model tends to stop 1 to 3 m early
CLOSER_SPEED = 6.0  # m/s, only for the end of the stop
CLOSER_MODEL_DECEL = 0.3  # m/s^2, the model has to be stopping
CLOSER_SHORT = (0.3, 4.0)  # m the model stops short of our stop: otherwise it's stopping for something else
CLOSER_EXTRA = 3.0  # m, never further than this past where the model would stop
CLOSER_RELIEF = 1.0  # m/s^2, never brake this much less than the model wants
CLOSER_MAX_DECEL = 2.0  # m/s^2, to finish the stop
CLOSER_MODEL_GOES = 0.3  # m/s^2, the model drives off: it isn't our light, or it's green by now
CLOSER_HARD_BRAKE = [-3.5, -2.5]  # m/s^2, the model braking this hard sees something else: no relief, all of it

# A short gas at a red light, from a standstill, is the driver moving up to the line, not driving through
NUDGE_MAX_SPEED = 1.0  # m/s, the gas has to start from about a standstill
NUDGE_MAX_TIME = 1.5  # s of gas, longer means the driver goes
CREEP_SPEED = 1.8  # m/s
CREEP_DECEL = 0.6  # m/s^2, to the line
CREEP_ACCEL = 0.5  # m/s^2

# Start on green
GREEN_MODEL_X = 30.0  # m the model plans to drive in 10 s: 41 and more at real greens, up to 8 at another lane's
GREEN_MODEL_TIME = 0.5  # s it has to
GREEN_MAX_DISTANCE = 10.0  # m, further away it's another light
GREEN_CLEAR = 20.0  # m without a car ahead
GREEN_ACCEL = 0.6  # m/s^2
GREEN_DONE_SPEED = 2.0  # m/s, from here on the model drives


class TrafficLightHelper:
  """Shows the traffic light the car reports (CarStateSP) and warns when openpilot isn't braking enough to stop at the line.
  With RedLightStop it also brakes harder when the model is already slowing for a red light but would stop too far. It never
  speeds the car up: the reported light can belong to another lane.
  A short gas from a standstill at a red light only moves the car up: it creeps to the line and stops there.
  With GreenLightStart it starts by itself when the light it waited at turns green and the model sees a way ahead.
  With RedLightStopCloser the very end of the model's stop is stretched, so the car stops at the line and not well before it."""

  def __init__(self):
    self._params = Params()
    self.frame = -1
    self._v_ego = 0.0
    self._gas_prev = self._gas_new = False
    self._read_params()
    self.reset()

  def _read_params(self) -> None:
    self.enabled = self._params.get_bool("CarTrafficLight")
    self.stop_enabled = self.enabled and self._params.get_bool("RedLightStop")
    self.closer_enabled = self.enabled and self._params.get_bool("RedLightStopCloser")
    self.green_enabled = self.enabled and self._params.get_bool("GreenLightStart")

  def reset(self) -> None:
    self.color = NONE
    self.distance = 0.0
    self.alert = False
    self._new_color = NONE
    self._new_color_time = 0.0
    self._lost_time = 0.0
    self._red_time = 0.0
    self._stop_time = 0.0  # red or yellow
    self._yellow_time = 0.0
    self._overshoot_time = 0.0
    self._alerted = False
    self._last_distance = -1.0
    self._reset_stop()
    self._stop_cancelled = False
    self._gas_used = False  # at this light
    self._gas_time: float | None = None  # s of the gas that started from a standstill at a red light
    self._creep_left: float | None = None  # m to the nearest line reported since
    self._waited = False  # stood at this light while it was red
    self._green_time = 0.0
    self._green_trust = GreenTrust()
    self._way_time = 0.0
    self.starting = False
    self._reset_closer()

  def _reset_closer(self) -> None:
    self._closer_left = 0.0
    self._closer_floor: float | None = None
    self.closer_should_stop = False

  @property
  def line_distance(self) -> float:
    """From the front bumper to the line"""
    return max(self.distance - LINE_OFFSET, 0.0)

  def _reset_stop(self) -> None:
    self.stopping = False
    self._firm = False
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
          self._stop_time = 0.0
          self._yellow_time = 0.0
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
    self._stop_time = self._stop_time + DT_MDL if self.color in (RED, YELLOW) else 0.0
    self._yellow_time = self._yellow_time + DT_MDL if self.color == YELLOW else 0.0
    if self.color != RED:
      self._alerted = False
    if self.color not in (RED, YELLOW):
      self._stop_cancelled = False
      self._gas_used = False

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
    if not self.stop_enabled or not engaged or self._stop_cancelled or self.color not in (RED, YELLOW):
      self._reset_stop()
      return

    decel = v_ego ** 2 / (2 * max(self.distance - STOP_DISTANCE, 0.5))
    if not self.stopping:
      if self.color == RED:
        self._firm = False
        ready = self._stop_time > STOP_RED_TIME and self.distance < MAX_DISTANCE and decel <= MAX_DECEL
      else:  # there's still time for a gentle stop, or no time to pass before the red
        yellow_left = YELLOW_LENGTH - YELLOW_SEEN_LATE - self._yellow_time
        self._firm = decel > YELLOW_MAX_DECEL and self.line_distance > v_ego * yellow_left
        ready = self._stop_time > YELLOW_TIME and self.distance < YELLOW_MAX_DISTANCE and \
                decel <= (YELLOW_FIRM_DECEL if self._firm else YELLOW_MAX_DECEL)
      self.stopping = ready and self._lost_time == 0.0 and v_ego > MIN_SPEED and model_accel < MODEL_SLOWS and decel > START_DECEL
      if not self.stopping:
        return
      self.accel = min(plan_accel, 0.0)  # from what the car is doing now

    assert self.accel is not None
    target = -min(decel, FIRM_HOLD_DECEL if self._firm else HOLD_MAX_DECEL) if v_ego > 0.5 else -0.5
    jerk = FIRM_JERK if self._firm else BRAKE_JERK
    self.accel = float(np.clip(target, self.accel - jerk * DT_MDL, self.accel + jerk * DT_MDL))
    self.should_stop = v_ego < 0.3

  def _update_closer(self, v_ego: float, model_accel: float, allowed: bool) -> None:
    left = self.distance - STOP_DISTANCE
    if not self.closer_enabled or not allowed or self.color != RED or self._red_time < STOP_RED_TIME or self._gas_used:
      self._reset_closer()
      return

    if self._closer_floor is None:
      if self._lost_time > 0.0 or left <= 0.0 or not 0.3 < v_ego < CLOSER_SPEED or model_accel > -CLOSER_MODEL_DECEL:
        return
      model_stop = v_ego ** 2 / (2 * -model_accel)
      if not CLOSER_SHORT[0] < left - model_stop < CLOSER_SHORT[1]:
        return
      self._closer_left = model_stop + CLOSER_EXTRA
    elif model_accel > CLOSER_MODEL_GOES:
      self._reset_closer()
      return
    else:
      self._closer_left -= v_ego * DT_MDL
    # a stop it stretches it also finishes, whatever the model asks for in between, and holds until the light changes
    self._closer_floor = max(-v_ego ** 2 / (2 * max(min(self._closer_left, left), 0.1)), -CLOSER_MAX_DECEL)
    if v_ego < 0.5 or min(self._closer_left, left) <= 0.0:
      self._closer_floor = min(self._closer_floor, -0.5)
    self.closer_should_stop = v_ego < 0.3

  def _update_creep(self, v_ego: float, gas: bool, brake: bool, engaged: bool, lead: bool) -> None:
    """After a short gas from a standstill at a red light: to the line slowly, and stop. To the nearest line reported on the
    way, because the car may report two in turn, one behind the other."""
    if not self.stop_enabled or not engaged or brake or lead or self.color != RED:
      self._gas_time = self._creep_left = None
      return
    if gas:
      if self._gas_time is None and self._gas_new and v_ego < NUDGE_MAX_SPEED:
        self._gas_time = 0.0
      self._creep_left = None
      if self._gas_time is not None:
        self._gas_time += DT_MDL
      return
    if self._gas_time is not None and self._creep_left is None and self._gas_time <= NUDGE_MAX_TIME and self.distance < MAX_DISTANCE:
      self._creep_left = self.distance
    self._gas_time = None
    if self._creep_left is not None:
      self._creep_left = min(self._creep_left - v_ego * DT_MDL, self.distance)

  @property
  def creep_accel(self) -> float | None:
    if self._creep_left is None:
      return None
    left = self._creep_left - STOP_DISTANCE
    if left <= 0.3:
      return -0.5 if self._v_ego < 0.5 else -min(self._v_ego ** 2 / (2 * max(left + 1.0, 0.5)) + 0.3, HOLD_MAX_DECEL)
    target = min(CREEP_SPEED, (2 * CREEP_DECEL * left) ** 0.5)
    return float(np.clip(target - self._v_ego, -HOLD_MAX_DECEL, CREEP_ACCEL))

  @property
  def creep_should_stop(self) -> bool:
    return self._creep_left is not None and self._creep_left - STOP_DISTANCE <= 0.3 and self._v_ego < 0.3

  def _update_green(self, v_ego: float, model_x: float, reported: int, allowed: bool) -> None:
    """The light the car stood at turned green, the model plans to drive, and nothing stands ahead"""
    self._green_trust.update(reported, v_ego)
    if self.color == RED:
      self._waited = v_ego < 0.3 and self.distance < GREEN_MAX_DISTANCE
    if not self.green_enabled or not allowed or self.color != GREEN or not self._waited or v_ego > GREEN_DONE_SPEED:
      if self.color != RED and (self.color != GREEN or v_ego > GREEN_DONE_SPEED):
        self._waited = False
      self._green_time = self._way_time = 0.0
      self.starting = False
      return
    self._green_time = self._green_time + DT_MDL if reported in (NONE, GREEN) else 0.0
    self._way_time = self._way_time + DT_MDL if model_x > GREEN_MODEL_X else 0.0
    self.starting |= self._green_time >= self._green_trust.green_time and self._way_time >= GREEN_MODEL_TIME
    # the model stopped seeing a way ahead, or another light took over: back to the model
    self.starting &= model_x > GREEN_MODEL_X / 2 and reported in (NONE, GREEN)

  def start_on_green(self, accel: float, should_stop: bool) -> tuple[float, bool]:
    """The model's acceleration and whether it stands still, starting on green"""
    return (max(accel, GREEN_ACCEL), False) if self.starting else (accel, should_stop)

  @property
  def stop_accels(self) -> list[tuple[float, bool]]:
    """The most acceleration, and whether to stop, for the stops this makes"""
    stops = [] if self.accel is None else [(self.accel, self.should_stop)]
    if (creep := self.creep_accel) is not None:
      stops.append((creep, self.creep_should_stop))
    return stops if self._closer_floor is None else [*stops, (self._closer_floor, self.closer_should_stop)]

  def stretch_stop(self, accel: float) -> float:
    """The model's acceleration, braking less for the last meters to the line"""
    if self._closer_floor is None:
      return accel
    return max(accel, min(self._closer_floor, accel + float(np.interp(accel, CLOSER_HARD_BRAKE, [0.0, CLOSER_RELIEF]))))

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
    # only gas while openpilot drives: before that the driver was just driving up to the light
    self._gas_used |= CS.gasPressed and sm['carControl'].longActive
    self._v_ego = CS.vEgo
    self._gas_new = CS.gasPressed and not self._gas_prev
    self._gas_prev = CS.gasPressed
    self._update_stop(CS.vEgo, model_accel, plan_accel, sm['carControl'].longActive, CS.gasPressed or (blinker and not self.stopping))

    lead = sm['radarState'].leadOne
    lead_before_line = lead.present and lead.dRel < self.distance
    clear = not lead.present or lead.dRel > self.distance + JUMP
    # with a blinker on too, in a turn lane say: the model is already stopping just short of this very line
    self._update_closer(CS.vEgo, model_accel, sm['carControl'].longActive and clear and not (CS.gasPressed or CS.brakePressed))

    self._update_creep(CS.vEgo, CS.gasPressed, CS.brakePressed, sm['carControl'].longActive, lead_before_line)
    if self.green_enabled:
      model_x = sm['modelV2'].position.x
      self._update_green(CS.vEgo, model_x[-1] if len(model_x) else 0.0, CS_SP.trafficLightColor, sm['carControl'].longActive and
                         not (CS.gasPressed or CS.brakePressed or blinker) and not (lead.present and lead.dRel < GREEN_CLEAR))

    # whichever is braking harder: the car now, what the model asks for, or the stop
    decel = -min(CS.aEgo, model_accel, self.accel or 0.0)
    # with a blinker on the light is likely for another lane
    allowed = sm['carControl'].longActive and not (CS.gasPressed or CS.brakePressed or blinker) and \
              not (lead_before_line and lead.vLead > CS.vEgo - LEAD_KEEPS_GOING)
    self._update_alert(CS.vEgo, decel, allowed)
    if self.alert:
      events_sp.add(custom.OnroadEventSP.EventName.redLightAhead)
