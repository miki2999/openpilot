"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math

from openpilot.common.parameterized import parameterized
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.sunnypilot.onroad.nav_card import NavCardState, wakes_screen
from openpilot.selfdrive.ui.sunnypilot.ui_state import NavScreenWake


class TestNavCard(OpenpilotTestCase):
  def test_grows_near_a_turn_and_shrinks_past_it(self):
    card = NavCardState()
    card.update(True, 900., 14.)
    assert card.shown and not card.expanded
    card.update(True, 205., 14.)
    assert card.expanded
    card.update(True, -5., 5.)
    assert card.expanded
    card.update(True, 800., 10.)
    assert card.shown and not card.expanded

  def test_stays_full_while_slowing_down(self):
    card = NavCardState()
    card.update(True, 440., 30.)
    assert card.expanded
    card.update(True, 400., 0.)
    assert card.expanded

  def test_stays_full_for_a_close_next_turn(self):
    card = NavCardState()
    card.update(True, 5., 10.)
    card.update(True, 120., 10.)
    assert card.expanded

  def test_a_gps_error_is_not_the_next_turn(self):
    card = NavCardState()
    card.update(True, 440., 30.)
    card.update(True, 460., 10.)
    assert card.expanded

  @parameterized.expand([(False, 50.), (True, math.nan), (True, math.inf)])
  def test_hidden_without_a_valid_instruction(self, valid, distance):
    card = NavCardState()
    card.update(True, 50., 10.)
    card.update(valid, distance, 10.)
    assert not card.shown and not card.expanded

  def test_screen(self):
    card = NavCardState()
    expected = {None: (False, False, False), 900.: (False, False, True), 100.: (False, True, True)}
    for distance, wakes in expected.items():
      if distance is not None:
        card.update(True, distance, 10.)
      assert tuple(wakes_screen(s, card) for s in NavScreenWake) == wakes
