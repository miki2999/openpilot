"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from itertools import pairwise

from openpilot.common.parameterized import parameterized
from openpilot.common.realtime import DT_CTRL
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.turn_yield import RETURN_RATE, TurnYield


class TestTurnYield(OpenpilotTestCase):
  def setup_method(self):
    self.turn = TurnYield()
    self.turn.enabled = True

  def run_for(self, seconds, side=1., torque=0., wanted=0.1, actual=0.08, v=4.5, lat=True):
    out = None
    for _ in range(round(seconds / DT_CTRL)):
      out = self.turn.update(lat, v, torque * side, abs(torque) > 1., wanted * side, actual * side) * side
    return out

  @parameterized.expand([(1.,), (-1.,)])
  def test_follows_the_driver_and_comes_back_slowly(self, side):
    assert self.run_for(1., side) == 0.1
    assert self.run_for(0.5, side, torque=2., actual=0.05) == 0.05
    assert abs(self.run_for(1., side, actual=0.05) - 0.05 - RETURN_RATE) < 1e-6
    assert self.run_for(5., side, actual=0.09) == 0.1 and self.turn.cap is None

  def test_never_more_than_the_model(self):
    self.run_for(0.5, torque=2., actual=0.05)
    assert self.run_for(0.1, wanted=0.03) == 0.03 and self.turn.cap is None  # out of the turn

  def test_steering_into_the_turn_gives_it_back(self):
    self.run_for(0.5, torque=2., actual=0.05)
    assert abs(self.run_for(0.2, torque=-2., actual=0.06) - 0.06) < 0.005  # goes along with the wheel at first
    assert self.run_for(0.2, torque=-2., actual=0.065) == 0.1

  @parameterized.expand([(1.,), (-1.,)])
  def test_no_shaking_against_the_hands(self, side):
    # 21:36:32 on 30.12: Nm out of the turn, every 0.1 s. The request went between 0.025 and 0.055 five times a second
    torques = [1.36, -.45, -.74, 1.52, -2.46, 1.03, -1.23, .81, -1., -.55, 1.14, -1.37, 1.06, -1.21, .3, -.44, -1.3, 1.04, -.15, -1.61, 1.27, -.89, 1.8]
    sent = []
    for torque in torques:
      for _ in range(10):
        sent.append(self.turn.update(True, 2.6, torque * side, True, 0.05 * side, 0.025 * side) * side)
    assert max(sent[1:]) < 0.035
    assert max(abs(b - a) for a, b in pairwise(sent[1:])) < 0.01

  def test_letting_go_is_not_steering_into_the_turn(self):
    # 00:02:36 on 29.12.: the torque swings back a little as the driver lets go, still reported as pressed
    self.run_for(0.5, torque=2., actual=0.04)
    assert self.turn.update(True, 4., -0.3, True, 0.08, 0.04) < 0.041

  def test_wheel_held_straight(self):
    assert 0. < self.run_for(0.5, torque=2., actual=-0.02) < 1e-5
    assert self.run_for(1.) > 0.01

  def test_only_in_slow_turns(self):
    assert self.run_for(0.5, torque=2., actual=0.05, v=12.) == 0.1
    assert self.run_for(0.5, torque=2., actual=0.005, wanted=0.01) == 0.01

  def test_reset(self):
    self.run_for(0.5, torque=2., actual=0.05)
    self.run_for(0.02, lat=False)
    assert self.run_for(0.02) == 0.1
    self.run_for(0.5, torque=2., actual=0.05)
    assert self.run_for(0.02, side=-1.) == 0.1
    self.turn.enabled = False
    assert self.run_for(0.5, torque=2., actual=0.05) == 0.1
