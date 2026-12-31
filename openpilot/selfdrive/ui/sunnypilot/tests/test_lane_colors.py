"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.onroad.lane_colors import LaneColor, lane_color
from openpilot.sunnypilot.selfdrive.controls.lib.car_lanes import BOTH, NO_LANE, ONLY_LEFT, ONLY_RIGHT, UNKNOWN


class TestLaneColors(OpenpilotTestCase):
  def test_red_with_a_car_there_whatever_else(self):
    for left in (True, False):
      for blinker in (True, False):
        for lanes in range(5):
          assert lane_color(left, blinker, True, lanes) == LaneColor.CAR

  def test_green_only_when_signaling_to_a_lane(self):
    for left, yes in ((True, (BOTH, ONLY_LEFT)), (False, (BOTH, ONLY_RIGHT))):
      for lanes in (UNKNOWN, NO_LANE, ONLY_LEFT, ONLY_RIGHT, BOTH):
        assert (lane_color(left, True, False, lanes) == LaneColor.FREE) == (lanes in yes)
        assert lane_color(left, False, False, lanes) == LaneColor.NONE
