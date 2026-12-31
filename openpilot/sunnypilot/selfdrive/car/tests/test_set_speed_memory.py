"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.car.set_speed_memory import SetSpeedMemory
from openpilot.sunnypilot.selfdrive.controls.lib.speed_limit.common import Mode

LIMIT = 90 / 3.6


class TestSetSpeedMemory(OpenpilotTestCase):
  def setup_method(self):
    self.start()

  def start(self, enabled=True, mode=Mode.information, brand="tesla", op_long=True):
    Params().put_bool("SetSpeedMemory", enabled, block=True)
    Params().put("SpeedLimitMode", int(mode), block=True)
    self.memory = SetSpeedMemory(SimpleNamespace(brand=brand, openpilotLongitudinalControl=op_long, steerRatio=12., wheelbase=2.88))

  def drive(self, engaged, set_kph, v_kph=0., seconds=1., limit=LIMIT, angle=0.):
    CS = SimpleNamespace(vEgo=v_kph / 3.6, steeringAngleDeg=angle, cruiseState=SimpleNamespace(enabled=engaged))
    for _ in range(int(seconds * 100)):
      out = self.memory.update(CS, limit, set_kph)
    return out

  def stop(self, **kwargs):
    assert self.drive(True, 89., 89.) == 89.
    self.drive(False, 40., 40., seconds=2.)  # braking: the car shows the current speed
    self.drive(False, 15., **({"seconds": 20.} | kwargs))

  def test_back_to_the_speed_before_the_stop(self):
    self.stop()
    assert self.drive(True, 15.) == 89. and self.memory.active
    assert self.drive(True, 15., 60., seconds=10.) == 89.

  def test_scroll_wheel(self):
    self.stop()
    self.drive(True, 15.)
    for set_kph in range(16, 90):  # scrolling up out of habit
      assert self.drive(True, float(set_kph), seconds=0.05) == 89.
    assert self.drive(True, 95.) == 95. and not self.memory.active

    self.start()
    self.stop()
    self.drive(True, 15.)
    self.drive(True, 40.)
    assert self.drive(True, 30.) == 79.

  def test_never_above_what_was_set(self):
    self.stop()
    highest = 0.
    for set_kph in (15., 60., 30., 80., 20., 88., 15., 70.):
      highest = max(highest, self.drive(True, set_kph))
    assert highest == 89.

  def test_second_light(self):
    self.stop()
    self.drive(True, 15.)
    self.drive(True, 15., 60.)
    self.drive(False, 15., 0., seconds=20.)
    assert self.drive(True, 15.) == 89.

  def test_the_car_catches_up(self):
    self.memory.enabled = True
    self.stop()
    self.drive(True, 15.)
    self.memory.speed = 50.
    assert self.drive(True, 15.) == 50.
    self.memory.speed = 10.
    assert self.drive(True, 15.) == 15. and not self.memory.active

  def test_not_the_same_situation(self):
    for kwargs in ({"seconds": 260.}, {"v_kph": 40., "seconds": 25.}, {"v_kph": 15., "seconds": 10., "angle": 200.}):
      self.start()
      self.stop(**kwargs)
      assert self.drive(True, 15.) == 15., kwargs

  def test_lower_limit(self):
    self.stop()
    assert self.drive(True, 15., limit=50 / 3.6) == 15.
    self.start()
    self.stop()
    assert self.drive(True, 15., limit=0.) == 89.  # not read right now
    assert self.drive(True, 15., 80., limit=50 / 3.6) == 89.  # never drops to the car's 15 km/h on the way

  def test_not_above_the_limit(self):
    for before, now in ((50., 50.), (50., 0.)):  # 0: not read right now, the last one counts
      self.start()
      assert self.drive(True, 99., 89., limit=before / 3.6) == 99.
      self.drive(False, 15., seconds=20., limit=before / 3.6)
      self.assertAlmostEqual(self.drive(True, 15., limit=now / 3.6), 50.)
      self.assertAlmostEqual(self.drive(True, 15., 45., limit=60 / 3.6), 50.)  # it doesn't come back up by itself
      assert self.drive(True, 60., 45.) == 60. and not self.memory.active  # the driver can

  def test_no_limit_known(self):
    assert self.drive(True, 89., 89., limit=0.) == 89.
    self.drive(False, 15., seconds=20., limit=0.)
    assert self.drive(True, 15., limit=0.) == 89.

  def test_limit_of_the_cars_own_speed(self):
    assert self.drive(True, 89., 89., limit=15 / 3.6) == 89.
    self.drive(False, 15., seconds=20., limit=15 / 3.6)
    assert self.drive(True, 15., limit=15 / 3.6) == 15. and not self.memory.active

  def test_engaging_while_driving_uses_the_current_speed(self):
    self.stop()
    assert self.drive(True, 45., 45.) == 45.

  def test_set_by_the_driver(self):
    self.stop()
    assert self.drive(True, 60., 0.) == 60.  # more than the car would set by itself

  def test_off(self):
    for kwargs in ({"enabled": False}, {"mode": Mode.assist}, {"brand": "toyota"}, {"op_long": False}):
      self.start(**kwargs)
      self.stop()
      assert self.drive(True, 15.) == 15., kwargs
