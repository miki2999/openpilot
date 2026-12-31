"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.cereal import custom
from openpilot.common.realtime import DT_MDL

RED, GREEN = 1, 2  # CarStateSP.trafficLightColor
STOP_SIGN, ROUNDABOUT, LINE = 2, 13, 22  # CarStateSP.roadControlType: 22 is a line at a junction, with or without a sign

MIN_SPEED = 3.0  # m/s
DISTANCE = (3.0, 25.0)  # m
RED_TIME = 3.0  # s since a red light, for a line without a stop sign
GREEN_TIME = 10.0  # s since a green light: it is green for the stop sign under it too
ROUNDABOUT_TIME = 6.0  # s
MIN_DECEL = 1.0  # m/s^2 to stop at the line, less can wait
MARGIN = 0.3  # m/s^2, braking about enough already
REPEAT_TIME = 10.0  # s


class StopLineAlert:
  """Warns before a stop line that isn't a light's, when the car isn't slowing for it: a stop sign, or a second line right
  after a red light, as in a right turn into a junction (20:41 on 31.12: 25 km/h, 18 m before it, and nothing braked).
  It only warns. The car also reports such lines where nobody stops, so braking for them would be wrong."""

  def __init__(self):
    self.reset()

  def reset(self) -> None:
    self._since_red = self._since_green = self._since_roundabout = self._since_alert = float("inf")

  def update(self, sm, events_sp, enabled: bool) -> None:
    CS, CS_SP = sm['carState'], sm['carStateSP']
    if not enabled:
      self.reset()
      return
    for name in ("_since_red", "_since_green", "_since_roundabout", "_since_alert"):
      setattr(self, name, getattr(self, name) + DT_MDL)
    kind, distance = CS_SP.roadControlType, CS_SP.roadControlDistance
    if CS_SP.trafficLightColor == RED:
      self._since_red = 0.0
    elif CS_SP.trafficLightColor == GREEN:
      self._since_green = 0.0
    if kind == ROUNDABOUT:
      self._since_roundabout = 0.0

    line = kind == STOP_SIGN or (kind == LINE and self._since_red < RED_TIME)
    if not line or not DISTANCE[0] < distance < DISTANCE[1] or CS.vEgo < MIN_SPEED or self._since_green < GREEN_TIME or \
       self._since_roundabout < ROUNDABOUT_TIME or self._since_alert < REPEAT_TIME:
      return
    needed = CS.vEgo ** 2 / (2 * max(distance - 1.0, 1.0))
    if sm['carControl'].longActive and not CS.brakePressed and needed > MIN_DECEL and -CS.aEgo < needed - MARGIN:
      events_sp.add(custom.OnroadEventSP.EventName.stopLineAhead)
      self._since_alert = 0.0
