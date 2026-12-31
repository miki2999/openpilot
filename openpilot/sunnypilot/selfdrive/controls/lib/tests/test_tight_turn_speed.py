"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import numpy as np

from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.tight_turn_speed import MAX_DECEL, TightTurnSpeed

KPH = 1 / 3.6


class TestTightTurnSpeed(OpenpilotTestCase):
  def setup_method(self):
    Params().put_bool("TightTurnSpeed", True, block=True)

  def turn(self, v, tightest, model=0.4, steer=16., hold=12., side=-1., allowed=True):
    """Into a turn over some meters and through it, the model asking for speed. Returns speed, curvature, accel, active per frame"""
    c = TightTurnSpeed()
    out, s, a = [], 0., 0.
    while s < 10. + steer + hold + 30.:
      k = side * tightest * float(np.interp(s, [10., 10. + steer, 10. + steer + hold, 10. + 2 * steer + hold], [0., 1., 1., 0.]))
      c.update(k, v, a, allowed)
      a = min(model, c.a_target) if c.active else model
      v += a * DT_MDL
      s += v * DT_MDL
      out.append((v, abs(k), a, c.active))
    return np.array(out)

  def test_a_junction_turn_stays_under_the_steering_limit(self):
    # 21:40 on 30.12: 25 km/h into a 17 m turn, still speeding up
    for side in (-1., 1.):
      o = self.turn(25 * KPH, 1 / 17., side=side)
      assert (o[:, 0] ** 2 * o[:, 1]).max() < 3.0  # what openpilot may steer
      assert o[:, 2].min() >= -MAX_DECEL
      assert o[:, 0].min() > 18 * KPH  # no crawling
    off = self.turn(25 * KPH, 1 / 17., allowed=False)
    assert (off[:, 0] ** 2 * off[:, 1]).max() > 3.  # what it does without

  def test_leaves_a_slow_turn_and_wide_curves_alone(self):
    for v, tightest in ((15 * KPH, 1 / 17.), (35 * KPH, 1 / 90.), (90 * KPH, 1 / 300.)):
      o = self.turn(v, tightest, model=0.)
      assert o[:, 2].min() > -0.05, (v, tightest)

  def test_no_braking_jerk(self):
    o = self.turn(35 * KPH, 1 / 17.)
    assert np.diff(o[:, 2]).min() > -1.05 * DT_MDL - 0.5 * DT_MDL

  def test_off_by_default(self):
    Params().remove("TightTurnSpeed")
    assert not self.turn(35 * KPH, 1 / 17.)[:, 3].any()
