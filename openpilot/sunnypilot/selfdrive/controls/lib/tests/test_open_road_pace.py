"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.open_road_pace import PACE_ACCEL, OpenRoadPace


class TestOpenRoadPace(OpenpilotTestCase):
  def setup_method(self):
    self.start()

  def start(self):
    Params().put_bool("OpenRoadPace", True, block=True)
    self.pace = OpenRoadPace()

  def run_pace(self, model=-0.08, accel=None, v=20., plan=0.2, curve=0., light=0, stop=False, seconds=4., lead=None, **blinkers):
    CS = SimpleNamespace(vEgo=v, **({"leftBlinker": False, "rightBlinker": False} | blinkers))
    position = SimpleNamespace(x=[0., (v + plan) * 10], t=[0., 10.])
    lead_one = SimpleNamespace(present=lead is not None, dRel=lead or 0.)
    sm = {"carState": CS, "radarState": SimpleNamespace(leadOne=lead_one),
          "modelV2": SimpleNamespace(position=position, action=SimpleNamespace(desiredAcceleration=model, shouldStop=stop))}
    for _ in range(int(seconds * 20)):
      out = self.pace.update(sm, model if accel is None else accel, curve, light)
    return out

  def test_lifts_a_held_speed(self):
    assert 0.4 < self.run_pace() <= PACE_ACCEL
    assert 0.4 < self.run_pace(lead=30.) <= PACE_ACCEL

  def test_leaves_everything_else_alone(self):
    for kwargs in ({"model": -0.5}, {"plan": -1.5}, {"curve": -0.1}, {"light": 1}, {"light": 3}, {"stop": True}, {"v": 5.}, {"lead": 12.},
                   {"leftBlinker": True}, {"rightBlinker": True}):
      self.start()
      model = kwargs.get("model", -0.08)
      assert self.run_pace(**kwargs) == model, kwargs

  def test_never_above_a_stronger_model(self):
    assert self.run_pace(model=1.2) == 1.2

  def test_drops_at_once(self):
    assert self.run_pace() > 0.4
    assert self.run_pace(model=-0.5, seconds=0.05) == -0.5

  def test_off_by_param(self):
    Params().put_bool("OpenRoadPace", False, block=True)
    self.pace = OpenRoadPace()
    assert self.run_pace() == -0.08
