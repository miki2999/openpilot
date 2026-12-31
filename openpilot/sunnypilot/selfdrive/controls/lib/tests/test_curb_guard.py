"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from types import SimpleNamespace

import numpy as np

from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.sunnypilot.selfdrive.controls.lib.curb_guard import EDGE_X, MIN_CURVATURE, MIN_SHARE, CurbGuard


def edge(radius=None, side=1.5):
  """The right road edge: straight, or around a corner of this radius, side m from the camera"""
  if radius is None:
    return np.full(33, side)
  x = np.array(ModelConstants.X_IDXS)
  return np.where(x < radius, side + radius - np.sqrt(np.maximum(radius ** 2 - np.minimum(x, radius) ** 2, 0.)), side + radius + (x - radius) * 5.)


class TestCurbGuard(OpenpilotTestCase):
  def setup_method(self):
    self.guard = CurbGuard()
    self.guard.enabled = True
    self.frame = 0

  def run_for(self, edge_y, wanted=0.1, seconds=2., v=5., torque=0., lat=True):
    out = []
    for i in range(int(seconds * 100)):
      if i % 5 == 0:
        self.frame += 1
      model = SimpleNamespace(frameId=self.frame, roadEdges=[SimpleNamespace(y=[-6.] * 33), SimpleNamespace(y=list(edge_y))])
      out.append(self.guard.update(lat, v, torque, model, wanted))
    return np.array(out)

  def test_same_points_as_the_model(self):
    np.testing.assert_allclose(EDGE_X, ModelConstants.X_IDXS[:len(EDGE_X)])

  def test_widens_a_turn_into_the_curb(self):
    o = self.run_for(edge())  # the curb goes straight on, the model turns into it
    assert MIN_CURVATURE <= o[-1] < 0.08
    assert np.abs(np.diff(o[5:])).max() < 0.005

  def test_leaves_a_turn_the_road_has(self):
    assert (self.run_for(edge(radius=9.), wanted=0.09) == 0.09).all()

  def test_never_gives_up_much_of_the_turn(self):
    for wanted in (0.06, 0.1, 0.17):
      assert self.run_for(edge(side=0.), wanted=wanted)[-1] >= max(MIN_SHARE * wanted, MIN_CURVATURE) - 1e-9

  def test_only_slow_right_turns(self):
    for kwargs in ({"wanted": -0.1}, {"wanted": 0.04}, {"v": 10.}, {"lat": False}):
      wanted = kwargs.get("wanted", 0.1)
      assert (self.run_for(edge(), **kwargs) == wanted).all(), kwargs

  def test_the_driver_steering_into_the_turn_wins(self):
    self.run_for(edge())
    assert self.run_for(edge(), torque=-2., seconds=0.5)[-1] == 0.1
    assert self.run_for(edge(), seconds=2.)[-1] == 0.1  # a while after too
    assert self.run_for(edge(), seconds=3.)[-1] < 0.1

  def test_a_swing_of_the_hands_is_not_steering_into_the_turn(self):
    # 21:23 on 28.12: the driver pulls out of the turn, and the torque swings back into it now and then
    limited = self.run_for(edge())[-1]
    for _ in range(5):
      assert self.run_for(edge(), torque=2., seconds=0.2).max() < limited + 0.002
      assert self.run_for(edge(), torque=-2., seconds=0.2).max() < limited + 0.002

  def test_off_by_default_and_without_edges(self):
    assert not CurbGuard().enabled
    model = SimpleNamespace(frameId=1, roadEdges=[])
    assert self.guard.update(True, 5., 0., model, 0.1) == 0.1
