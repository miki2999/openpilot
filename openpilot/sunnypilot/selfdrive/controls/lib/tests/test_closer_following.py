"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.closer_following import CloserFollowing


class TestCloserFollowing(OpenpilotTestCase):
  def setup_method(self):
    self.start(True)

  def start(self, enabled):
    Params().put_bool("CloserFollowing", enabled, block=True)
    self.closer = CloserFollowing()

  def drive(self, seconds=0.05, v=20., accel=0., present=True, crash=False, gap=50.):
    sm = {"carState": SimpleNamespace(vEgo=v), "radarState": SimpleNamespace(leadOne=SimpleNamespace(present=present, aLeadK=accel, dRel=gap))}
    for _ in range(round(seconds * 20)):
      scale = self.closer.update(sm, crash)
    return scale

  def test_normal_gap_while_the_lead_brakes_hard(self):
    assert self.drive() == 1.
    assert self.drive(accel=-2.5) == 0.
    assert self.drive(seconds=2.9) == 0.
    assert 0. < self.drive(seconds=1.) < 1.
    assert self.drive(seconds=2.) == 1.

  def test_never_creeps_closer_after_a_stop(self):
    self.drive(accel=-3.)
    assert self.drive(seconds=30., v=0.) == 0.

  def test_crash_check(self):
    assert self.drive(v=5., crash=True) == 0.

  def test_gentle_or_missing_lead_changes_nothing(self):
    assert self.drive(accel=-1.5) == 1.
    assert self.drive(accel=-4., present=False) == 1.

  def test_cut_in(self):
    assert self.drive(gap=26.) == 1.  # following at the closer gap
    assert self.drive(gap=15.) == 0.
    assert self.drive(gap=15., present=False, seconds=6.) == 1.

  def test_off_by_param(self):
    self.start(False)
    assert self.drive() == 0.
