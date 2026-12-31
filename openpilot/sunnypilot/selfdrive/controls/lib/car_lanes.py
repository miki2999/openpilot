"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL

UNKNOWN, NO_LANE, ONLY_LEFT, ONLY_RIGHT, BOTH = range(5)  # CarStateSP.lanesBeside

LANE_TIME = 0.5  # s the car has to say it without a break
SIGNAL_TIME = 1.0  # s of blinker before a lane change without a nudge
INSIST_TIME = 1.0  # s of nudge that changes lanes against what the car says


class CarLanes:
  """Whether there is a lane to change to, by the car's own computer: over about 50 km/h it says on which side it could change
  lanes. In five hours of recordings it was right in 53 of 57 lane changes it had an opinion on, and in the others the lane
  was just opening. Two switches use it. LaneChangeWaitForLane: with no lane there a nudge waits for one, unless the driver
  insists. LaneChangeByBlinker: with a lane there, and nothing in the blind spot, the blinker alone is enough, once per
  signal. When the car has no opinion everything is as without it."""

  def __init__(self):
    self._params = Params()
    self._frame = -1
    self.wait_enabled = self.blinker_enabled = False
    self.reset()

  def reset(self) -> None:
    self._left: bool | None = None
    self._changed = False
    self._signal_time = self._lane_time = self._insist_time = 0.0
    self.start = False  # change lanes without a nudge
    self.wait = False  # not even with one

  def update_params(self) -> None:
    self._frame += 1
    if self._frame % 50 == 0:
      self.wait_enabled = self._params.get_bool("LaneChangeWaitForLane")
      self.blinker_enabled = self._params.get_bool("LaneChangeByBlinker")

  def changing(self) -> None:
    """A lane change is under way: the next one without a nudge needs a new signal"""
    self._changed = True
    self.start = self.wait = False
    self._insist_time = 0.0

  def update(self, left: bool, lanes: int, nudge: bool, clear: bool) -> None:
    """While the driver signals. clear: no car in the blind spot, no road edge, no brake"""
    if left != self._left:
      self.reset()
      self._left = left
    self._signal_time += DT_MDL
    there = lanes in (BOTH, ONLY_LEFT if left else ONLY_RIGHT)
    self._lane_time = self._lane_time + DT_MDL if there and clear else 0.0
    self._insist_time = self._insist_time + DT_MDL if nudge else 0.0
    self.wait = self.wait_enabled and lanes != UNKNOWN and not there and self._insist_time < INSIST_TIME
    self.start = self.blinker_enabled and not self._changed and self._signal_time >= SIGNAL_TIME and self._lane_time >= LANE_TIME
