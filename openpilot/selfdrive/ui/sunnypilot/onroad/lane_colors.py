"""
Copyright (c) 2021-, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from enum import Enum

import numpy as np
import raylib_nb as rl
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.selfdrive.controls.lib.car_lanes import BOTH, ONLY_LEFT, ONLY_RIGHT
from openpilot.system.ui.lib.polygon import draw_polygon

LENGTH = 45.0  # m
LANE_WIDTH = 3.4  # m, when the model doesn't see the far line
WIDTHS = (2.6, 4.2)  # m
MARGIN = 0.15  # m to the lines
MIN_PROB = 0.3
MIN_SPEED = 8.0  # m/s


class LaneColor(Enum):
  NONE = None
  FREE = (40, 220, 110)
  CAR = (235, 45, 45)


def lane_color(left: bool, blinker: bool, blindspot: bool, lanes: int) -> LaneColor:
  """The lane beside: red with a car in the blind spot, green when signaling to a lane the car's own computer sees, with none"""
  if blindspot:
    return LaneColor.CAR
  if blinker and lanes in (BOTH, ONLY_LEFT if left else ONLY_RIGHT):
    return LaneColor.FREE
  return LaneColor.NONE


class LaneColorsRenderer:
  def __init__(self):
    self._points = [np.empty((0, 2), dtype=np.float32) for _ in range(2)]
    self._alpha = [FirstOrderFilter(0.0, 0.15, DT_MDL) for _ in range(2)]
    self._rgb = [LaneColor.CAR.value] * 2

  def update(self, renderer, max_distance: float) -> None:
    sm = ui_state.sm
    CS, lanes = sm['carState'], sm['carStateSP'].lanesBeside if sm.alive['carStateSP'] else 0
    if ui_state.lane_colors and (CS.leftBlinker or CS.rightBlinker) and CS.vEgo > MIN_SPEED:
      ui_state.reset_onroad_sleep_timer()  # an unlit screen shows nothing

    lines, probs = renderer._lane_lines, renderer._lane_line_probs
    for i, (blinker, blindspot, near, far, side) in enumerate(((CS.leftBlinker, CS.leftBlindspot, 1, 0, -1.0),
                                                               (CS.rightBlinker, CS.rightBlindspot, 2, 3, 1.0))):
      color = lane_color(i == 0, blinker, blindspot, lanes) if ui_state.lane_colors and CS.vEgo > MIN_SPEED else LaneColor.NONE
      if sm.updated['modelV2']:
        self._alpha[i].update(float(color != LaneColor.NONE))
      if color != LaneColor.NONE:
        self._rgb[i] = color.value
      line = lines[near].raw_points
      if self._alpha[i].x < 0.01 or len(line) == 0 or len(lines[far].raw_points) != len(line):
        self._points[i] = np.empty((0, 2), dtype=np.float32)
        continue
      width = float(np.clip((lines[far].raw_points[0, 1] - line[0, 1]) * side, *WIDTHS)) if probs[far] > MIN_PROB else LANE_WIDTH
      center = line.copy()
      center[:, 1] += side * width / 2
      distance = min(LENGTH, max_distance)
      self._points[i] = renderer._map_line_to_polygon(center, width / 2 - MARGIN, 0.0, renderer._get_path_length_idx(line[:, 0], distance), distance)

  def draw(self, rect: rl.Rectangle) -> None:
    for points, alpha, rgb in zip(self._points, self._alpha, self._rgb, strict=True):
      if points.size:
        draw_polygon(rect, points, rl.Color(*rgb, int(120 * alpha.x)))
