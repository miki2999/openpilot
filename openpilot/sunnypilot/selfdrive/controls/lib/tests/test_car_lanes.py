"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace

from openpilot.cereal import log
from openpilot.common.params import Params
from openpilot.common.parameterized import parameterized
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.sunnypilot.selfdrive.controls.lib.car_lanes import BOTH, NO_LANE, ONLY_LEFT, ONLY_RIGHT, UNKNOWN

State, Desire = log.LaneChangeState, log.Desire


class TestCarLanes(OpenpilotTestCase):
  def setup_method(self):
    self.start()

  def start(self, wait=True, blinker=True, timer=0):
    Params().put_bool("LaneChangeWaitForLane", wait, block=True)
    Params().put_bool("LaneChangeByBlinker", blinker, block=True)
    Params().put("AutoLaneChangeTimer", timer, block=True)
    self.dh = DesireHelper()

  def drive(self, seconds, lanes=UNKNOWN, left=True, signal=True, nudge=False, v=25., prob=0.5, blind=False, **kwargs):
    """Returns whether a lane change was asked of the model"""
    asked = False
    for _ in range(round(seconds / DT_MDL)):
      CS = SimpleNamespace(vEgo=v, leftBlinker=signal and left, rightBlinker=signal and not left, steeringPressed=nudge, brakePressed=False,
                           steeringTorque=(2. if left else -2.) if nudge else 0., leftBlindspot=blind and left, rightBlindspot=blind and not left,
                           gasPressed=False, steeringAngleDeg=0., standstill=False, aEgo=0.)
      for key, value in kwargs.items():
        setattr(CS, key, value)
      self.dh.update(CS, True, prob, lanes=lanes)
      asked |= self.dh.desire in (Desire.laneChangeLeft, Desire.laneChangeRight)
    return asked

  @parameterized.expand([(True, ONLY_LEFT), (True, BOTH), (False, ONLY_RIGHT), (False, BOTH)])
  def test_blinker_alone_with_a_lane_there(self, left, lanes):
    self.drive(1., lanes, signal=False)
    assert not self.drive(0.9, lanes, left)
    assert self.drive(0.3, lanes, left)
    assert self.dh.desire == (Desire.laneChangeLeft if left else Desire.laneChangeRight)

  def test_once_per_signal(self):
    self.drive(0.1, BOTH, signal=False)
    assert self.drive(2., BOTH)
    self.drive(0.1, BOTH, prob=0.)  # the model is done, the blinker still on
    assert self.dh.lane_change_state == State.preLaneChange
    assert not self.drive(5., BOTH)
    self.drive(0.5, BOTH, signal=False)
    assert self.drive(2., BOTH)

  @parameterized.expand([(UNKNOWN,), (NO_LANE,), (ONLY_RIGHT,)])
  def test_never_alone_without_a_lane(self, lanes):
    self.drive(0.1, lanes, signal=False)
    assert not self.drive(8., lanes)

  def test_never_alone_with_a_car_beside_or_the_brake(self):
    for kwargs in ({"blind": True}, {"brakePressed": True}):
      self.start()
      self.drive(0.1, BOTH, signal=False)
      assert not self.drive(5., BOTH, **kwargs), kwargs
      assert not self.drive(0.4, BOTH), kwargs  # nor at once after it's gone
      assert self.drive(0.3, BOTH), kwargs

  def test_nudge_waits_for_the_lane(self):
    self.start(blinker=False)
    self.drive(0.1, ONLY_RIGHT, signal=False)
    assert not self.drive(0.8, ONLY_RIGHT, nudge=True)
    assert self.drive(0.1, BOTH, nudge=True)  # it opened

  def test_insisting(self):
    self.start(blinker=False)
    self.drive(0.1, NO_LANE, signal=False)
    assert self.drive(1.2, NO_LANE, nudge=True)

  def test_no_opinion_is_as_before(self):
    self.drive(0.1, UNKNOWN, signal=False)
    assert self.drive(0.1, UNKNOWN, nudge=True)

  def test_off(self):
    self.start(wait=False, blinker=False)
    self.drive(0.1, BOTH, signal=False)
    assert not self.drive(5., BOTH)
    assert self.drive(0.1, NO_LANE, nudge=True)

  def test_lane_changes_off_stay_off(self):
    self.start(timer=-1)
    self.drive(0.1, BOTH, signal=False)
    assert not self.drive(5., BOTH) and not self.drive(2., BOTH, nudge=True)
