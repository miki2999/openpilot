"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import raylib_nb as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached

SIZE = 130  # px
FONT_SIZE = 46
COLORS = {
  1: rl.Color(235, 40, 40, 255),
  2: rl.Color(40, 200, 80, 255),
  3: rl.Color(250, 190, 30, 255),
}


class TrafficLightRenderer:
  """The light the car reports, under the speed: a colored circle and the distance to the stop line."""

  def __init__(self):
    self._font = gui_app.font(FontWeight.BOLD)
    self._color = 0
    self._distance = 0.0

  def update(self) -> None:
    alerts = ui_state.sm['longitudinalPlanSP'].e2eAlerts
    self._color = alerts.trafficLightColor if ui_state.sm.valid['longitudinalPlanSP'] else 0
    self._distance = alerts.stopLineDistance

  def render(self, rect: rl.Rectangle) -> None:
    if self._color not in COLORS:
      return

    box = rl.Rectangle(rect.x + rect.width / 2 - SIZE / 2, rect.y + 345, SIZE, SIZE + 55)
    rl.draw_rectangle_rounded(box, 0.3, 10, rl.Color(0, 0, 0, 150))
    rl.draw_circle_v(rl.Vector2(box.x + SIZE / 2, box.y + SIZE / 2 + 5), SIZE / 2 - 18, COLORS[self._color])

    distance = self._distance if ui_state.is_metric else self._distance * 3.281
    text = f"{round(distance)} {'m' if ui_state.is_metric else 'ft'}"
    size = measure_text_cached(self._font, text, FONT_SIZE)
    rl.draw_text_ex(self._font, text, rl.Vector2(box.x + (SIZE - size.x) / 2, box.y + SIZE - 2), FONT_SIZE, 0, rl.WHITE)
