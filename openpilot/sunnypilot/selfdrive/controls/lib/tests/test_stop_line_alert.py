"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace

from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.stop_line_alert import GREEN, LINE, RED, ROUNDABOUT, STOP_SIGN, StopLineAlert


class TestStopLineAlert(OpenpilotTestCase):
  def setup_method(self):
    self.alert = StopLineAlert()
    self.events = []

  def step(self, kind=0, distance=0., color=0, v=7., seconds=DT_MDL, enabled=True, a=0., brake=False, long_active=True):
    for _ in range(round(seconds / DT_MDL)):
      sm = {'carState': SimpleNamespace(vEgo=v, aEgo=a, brakePressed=brake), 'carControl': SimpleNamespace(longActive=long_active),
            'carStateSP': SimpleNamespace(trafficLightColor=color, roadControlType=kind, roadControlDistance=distance)}
      self.alert.update(sm, SimpleNamespace(add=self.events.append), enabled)
      distance -= v * DT_MDL
    return len(self.events)

  def test_second_line_after_a_red_light(self):
    # 20:41 on 31.12
    self.step(color=RED, seconds=0.5)
    self.step(seconds=0.3)
    assert self.step(LINE, 18.) == 1
    assert self.step(LINE, 17.6, seconds=2.) == 1  # once

  def test_stop_sign(self):
    assert self.step(STOP_SIGN, 20.) == 1

  def test_the_same_sign_under_a_green_light(self):
    # 20:12 on 29.12: the same junction
    self.step(color=GREEN, seconds=0.5)
    assert self.step(STOP_SIGN, 9., v=8.) == 0

  def test_a_line_nobody_stops_at(self):
    assert self.step(LINE, 18.) == 0
    self.step(color=RED, seconds=0.5)
    self.step(seconds=4.)
    assert self.step(LINE, 18.) == 0

  def test_roundabout(self):
    self.step(color=RED, seconds=0.5)
    self.step(ROUNDABOUT, 30., seconds=1.)
    assert self.step(LINE, 18.) == 0

  def test_quiet_when_it_is_handled(self):
    for kwargs in ({"brake": True}, {"long_active": False}, {"a": -1.5}, {"v": 2.}, {"enabled": False}, {"v": 4.}):
      assert self.step(STOP_SIGN, 20., **kwargs) == 0, kwargs

  def test_nothing_reported(self):
    self.step(color=RED, seconds=0.5)
    assert self.step(seconds=5.) == 0
