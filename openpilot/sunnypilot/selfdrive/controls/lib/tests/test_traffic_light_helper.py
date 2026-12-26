"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace

from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.traffic_light_helper import HOLD_TIME, TrafficLightHelper

NONE, RED, GREEN = 0, 1, 2


class TestTrafficLightHelper(OpenpilotTestCase):
  def setup_method(self):
    Params().put_bool("CarTrafficLight", True)
    self.helper = TrafficLightHelper()
    self.events = []

  def step(self, color=RED, distance=40., v=13., accel=0., long_active=True, **car_state):
    CS = dict(vEgo=v, aEgo=accel, gasPressed=False, brakePressed=False, leftBlinker=False, rightBlinker=False) | car_state
    sm = {"carState": SimpleNamespace(**CS), "carControl": SimpleNamespace(longActive=long_active),
          "carStateSP": SimpleNamespace(trafficLightColor=color, stopLineDistance=distance),
          "modelV2": SimpleNamespace(action=SimpleNamespace(desiredAcceleration=accel))}
    self.helper.update(sm, SimpleNamespace(add=self.events.append))

  def approach(self, distance=60., v=13., accel=0., **kwargs):
    while distance > 0 and v > 0:
      self.step(distance=distance, v=v, accel=accel, **kwargs)
      distance -= v * DT_MDL
      v += accel * DT_MDL
    return len(self.events)

  def test_warns_once_when_not_braking(self):
    assert self.approach() == 1

  def test_quiet_when_the_stop_is_planned(self):
    assert self.approach(accel=-1.5) == 0  # stops after 56 m

  def test_quiet_on_green(self):
    assert self.approach(color=GREEN) == 0

  def test_quiet_when_the_driver_handles_it(self):
    for kwargs in ({"brakePressed": True}, {"gasPressed": True}, {"leftBlinker": True}, {"long_active": False}):
      assert self.approach(**kwargs) == 0, kwargs

  def test_quiet_on_a_short_or_far_red(self):
    for _ in range(int(0.4 / DT_MDL)):
      self.step()
    for _ in range(40):
      self.step(color=NONE)
    for _ in range(60):
      self.step(distance=90., v=22.)
    assert not self.events

  def test_holds_through_a_dropout_and_counts_down(self):
    for _ in range(10):
      self.step(distance=40.)
    for _ in range(int(0.5 / DT_MDL)):
      self.step(color=NONE, distance=0.)
    assert self.helper.color == RED and abs(self.helper.distance - (40. - 13. * 0.5)) < 0.7
    for _ in range(int(HOLD_TIME / DT_MDL)):
      self.step(color=NONE, distance=0.)
    assert self.helper.color == NONE

  def test_off_by_param(self):
    Params().put_bool("CarTrafficLight", False)
    self.helper = TrafficLightHelper()
    assert self.approach() == 0 and self.helper.color == NONE
