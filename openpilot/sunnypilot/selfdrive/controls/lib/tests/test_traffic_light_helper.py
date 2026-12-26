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
    Params().put_bool("RedLightStop", False)
    self.helper = TrafficLightHelper()
    self.events = []

  def step(self, color=RED, distance=40., v=13., accel=0., long_active=True, **car_state):
    CS = dict(vEgo=v, aEgo=accel, gasPressed=False, brakePressed=False, leftBlinker=False, rightBlinker=False) | car_state
    sm = {"carState": SimpleNamespace(**CS), "carControl": SimpleNamespace(longActive=long_active),
          "carStateSP": SimpleNamespace(trafficLightColor=color, stopLineDistance=distance),
          "modelV2": SimpleNamespace(action=SimpleNamespace(desiredAcceleration=accel))}
    self.helper.update(sm, SimpleNamespace(add=self.events.append), accel)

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
    for i in range(60):
      self.step(distance=145. - 1.1 * i, v=22.)
    assert not self.events

  def test_holds_through_a_dropout_and_counts_down(self):
    for i in range(10):
      self.step(distance=40. - 13. * DT_MDL * (i - 9))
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


class TestRedLightStop(TestTrafficLightHelper):
  """Everything above has to hold with the stop on too, except that it takes over from the warning"""

  def setup_method(self):
    super().setup_method()
    Params().put_bool("RedLightStop", True)
    self.helper = TrafficLightHelper()

  def drive(self, v=13., line=60., model=lambda t: -0.4, color=lambda t: RED, lag=0.3, seconds=25., **kwargs):
    """The car follows the lower of the model and the stop with a lag, the line is reported twice a second in whole meters"""
    a, distance, reported, lowest = 0., line, line, 0.
    for i in range(int(seconds / DT_MDL)):
      t = i * DT_MDL
      if i % 10 == 0:
        reported = float(round(distance))
      self.step(color=color(t), distance=max(reported, 0.), v=v, accel=model(t), **kwargs)
      wanted = min(model(t), self.helper.accel if self.helper.accel is not None else 9.)
      a += (wanted - a) * DT_MDL / lag
      lowest = min(lowest, a)
      new_v = max(v + a * DT_MDL, 0.)
      distance -= (v + new_v) / 2 * DT_MDL
      v = new_v
    return v, distance, lowest

  def test_stops_at_the_line(self):
    for v, line in ((8., 40.), (11., 50.), (13.5, 60.), (13.5, 68.)):
      self.setup_method()
      speed, left, lowest = self.drive(v=v, line=line)
      assert speed == 0. and 1.5 < left < 6.5, (v, line, speed, left)
      assert lowest > -2.7, (v, line, lowest)
      assert self.helper.should_stop

  def test_nothing_without_the_model_slowing(self):
    self.drive(model=lambda t: 0.)
    assert self.helper.accel is None

  def test_too_late_is_only_a_warning(self):
    self.drive(v=12., line=20., model=lambda t: -0.5, seconds=1.5)
    assert self.helper.accel is None and len(self.events) == 1

  def test_green_and_gas_release(self):
    self.drive(seconds=3.)
    assert self.helper.accel is not None
    for _ in range(10):
      self.step(color=GREEN, distance=20., v=8., accel=-0.4)
    assert self.helper.accel is None

    self.setup_method()
    self.drive(seconds=3.)
    assert self.helper.accel is not None
    self.step(distance=20., v=8., accel=-0.4, gasPressed=True)
    assert self.helper.accel is None
    for _ in range(40):
      self.step(distance=20., v=8., accel=-0.4)
    assert self.helper.accel is None  # stays off for this light

  def test_never_speeds_up_and_no_jerk(self):
    last = None
    v, distance = 13., 60.
    for i in range(300):
      self.step(distance=float(round(distance + (6. if i % 7 == 0 else 0.))), v=v, accel=-0.5)
      accel = self.helper.accel
      if accel is not None:
        assert accel <= 0.
        if last is not None:
          assert abs(accel - last) <= 2.0 * DT_MDL + 1e-6
      last = accel
      v = max(v + min(-0.5, accel or 0.) * DT_MDL, 0.)
      distance -= v * DT_MDL

  def test_off_by_param_leaves_the_plan_alone(self):
    Params().put_bool("RedLightStop", False)
    self.helper = TrafficLightHelper()
    self.drive()
    assert self.helper.accel is None
