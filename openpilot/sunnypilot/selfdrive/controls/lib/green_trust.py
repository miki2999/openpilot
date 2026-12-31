"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.common.realtime import DT_MDL

RED, GREEN, YELLOW = 1, 2, 3  # CarStateSP.trafficLightColor

GREEN_TIME = 1.0  # s of green to believe it: single wrong ones took up to 0.8 s
DOUBTFUL_GREEN_TIME = 3.0  # s, at a light where the car mixed up two: wrong ones took up to 2 s
BACK_TO_RED_TIME = 0.5  # s of red after green, shorter is the change itself
DOUBT_TIME = 30.0  # s, it keeps happening at the same light, up to 14 s apart
MOVING_SPEED = 3.0  # m/s, the car left the light


class GreenTrust:
  """How long the light has to be green to believe it. The car reports one light, and doesn't say whose: with a red one for
  the lane and a green one for the next lane it goes back and forth between them. A light doesn't go from green to red
  without yellow, so once that happened, the next green has to last longer."""

  def __init__(self):
    self._green_seen = False
    self._red_time = 0.0
    self._doubt_left = 0.0

  @property
  def green_time(self) -> float:
    return DOUBTFUL_GREEN_TIME if self._doubt_left > 0.0 else GREEN_TIME

  def update(self, color: int, v_ego: float) -> None:
    self._doubt_left = max(self._doubt_left - DT_MDL, 0.0)
    if v_ego > MOVING_SPEED:
      self.__init__()
    elif color in (GREEN, YELLOW):
      self._green_seen = color == GREEN
      self._red_time = 0.0
    elif color == RED and self._green_seen:
      self._red_time += DT_MDL
      if self._red_time >= BACK_TO_RED_TIME:
        self._doubt_left = DOUBT_TIME
        self._green_seen = False
        self._red_time = 0.0
