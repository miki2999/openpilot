"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.car.cruise import V_CRUISE_UNSET
from openpilot.selfdrive.controls.lib.longitudinal_planner import A_CRUISE_MIN, get_cruise_accel
from openpilot.sunnypilot.selfdrive.controls.lib.scroll_slowdown import DECEL, ScrollSlowdown

KPH = 1 / 3.6


class TestScrollSlowdown(OpenpilotTestCase):
  def setup_method(self):
    Params().put_bool("ScrollSlowdown", True, block=True)
    self.scroll = ScrollSlowdown()

  def drive(self, v_kph, sets, seconds=30., allowed=True):
    """sets: (time, set speed in km/h). Returns time, speed in km/h and accel per frame, with the planner's own cruise law"""
    v, a, out = v_kph * KPH, 0., []
    for t in np.arange(0., seconds, DT_MDL):
      set_kph = [s for at, s in sets if at <= t][-1]
      a_min = self.scroll.update(set_kph, v, allowed)
      a = get_cruise_accel(set_kph * KPH, v, a, a, DT_MDL, min(A_CRUISE_MIN, a_min) if a_min is not None else A_CRUISE_MIN)
      v += a * DT_MDL
      out.append((t, v / KPH, a))
    return np.array(out)

  def reaches(self, o, kph):
    return o[np.argmax(o[:, 1] < kph), 0]

  def test_scrolled_down_before_a_turn(self):
    # 00:16:23 on 29.12: 73 km/h, scrolled to 20 in 10 s. The car was still at 54 after 12 s, and the driver braked with 4.9 m/s^2
    sets = [(0., 74.), (.5, 59.), (3., 54.), (4.5, 40.), (8., 35.), (8.5, 30.), (9.5, 25.), (10., 20.)]
    o = self.drive(73., sets)
    assert np.interp(12., o[:, 0], o[:, 1]) < 40.
    assert o[:, 2].min() >= -DECEL[1] - 1e-6
    assert o[:, 1].min() > 19.5  # no undershoot
    self.scroll.enabled = False
    Params().put_bool("ScrollSlowdown", False, block=True)
    assert np.interp(12., (off := self.drive(73., sets))[:, 0], off[:, 1]) > 50.

  def test_smooth(self):
    o = self.drive(90., [(0., 90.), (1., 40.)])
    assert abs(np.diff(o[:, 2])).max() <= 1.2 * DT_MDL + 1e-6
    end = o[o[:, 1] < 42., 2]
    assert end.min() > -0.7  # fades out before the set speed

  def test_a_small_step_is_the_usual_one(self):
    o = self.drive(90., [(0., 90.), (1., 85.)])
    assert o[:, 2].min() >= A_CRUISE_MIN - 1e-6

  def test_only_when_the_driver_lowers_it(self):
    for sets in ([(0., 50.)], [(0., 40.), (1., 50.)], [(0., V_CRUISE_UNSET), (1., 50.)]):  # after the gas, raised, just engaged
      self.scroll.reset()
      assert self.drive(90., sets, seconds=5.)[:, 2].min() >= A_CRUISE_MIN - 1e-6, sets

  def test_raising_it_or_the_gas_ends_it(self):
    assert self.scroll.update(90., 25., True) is None
    assert self.scroll.update(40., 25., True) == -DECEL[1]
    assert self.scroll.update(50., 25., True) is None
    assert self.scroll.update(40., 25., True) == -DECEL[1]
    assert self.scroll.update(40., 25., False) is None
    assert self.scroll.update(40., 25., True) is None

  def test_off_by_default(self):
    Params().remove("ScrollSlowdown")
    self.scroll = ScrollSlowdown()
    assert self.drive(90., [(0., 90.), (1., 40.)])[:, 2].min() >= A_CRUISE_MIN - 1e-6
