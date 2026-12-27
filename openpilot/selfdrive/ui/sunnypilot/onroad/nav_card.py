"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import itertools
import math
import time

import raylib_nb as rl

from openpilot.selfdrive.navigation.helpers import latest_gps_source
from openpilot.selfdrive.ui.mici.onroad.navigation import format_distance
from openpilot.selfdrive.ui.sunnypilot.onroad.developer_ui import DeveloperUiState
from openpilot.selfdrive.ui.sunnypilot.ui_state import NavScreenWake
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.navd.israel import in_israel, israel_time
from openpilot.system.ui.lib.application import gui_app, FontWeight
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.sunnypilot.lib.bidi import has_rtl, visual_order

# The full card shows from this far before a maneuver, whichever is farther
EXPAND_DISTANCE = 200.  # m
EXPAND_TIME = 15.  # s
# A distance to the maneuver longer than the shortest so far by this much is the next maneuver's, not a GPS error
NEXT_MANEUVER = 30.  # m

WIDTH = 690
SMALL_WIDTH = 500
MARGIN = 45
PADDING = 40
HEAD_HEIGHT = 190
STREET_HEIGHT = 85
LANES_HEIGHT = 115
FOOT_HEIGHT = 85
DEV_UI_WIDTH = 200
LANE_MAX_WIDTH = 150
MAX_LANES = 8
LABEL_SIZE = 56  # Hebrew has no capitals, so it looks smaller than the numbers beside it

BACKGROUND = rl.Color(20, 23, 24, 225)
ACCENT = rl.Color(93, 202, 165, 255)
ACTIVE_LANE = rl.Color(8, 80, 65, 255)
MUTED = rl.Color(185, 194, 198, 255)
DIM = rl.Color(114, 123, 128, 255)
LINE = rl.Color(69, 77, 82, 255)

# degrees from straight ahead, clockwise: Mapbox's maneuver modifiers and navInstruction's lane directions
ANGLES = {'uturn': 180, 'sharp left': -135, 'left': -90, 'slight left': -45, 'straight': 0, 'slight right': 45, 'right': 90, 'sharp right': 135,
          'slightLeft': -45, 'slightRight': 45}
ROUNDABOUTS = ('roundabout', 'rotary', 'roundabout turn', 'exit roundabout', 'exit rotary')

ARRIVAL_TEXT = "הגעה"
THEN_TEXT = "ואז"


class NavCardState:
  """Which card shows: none without a valid route instruction, a small one, or the full one from shortly before a maneuver
  until the car is past it."""

  def __init__(self):
    self.reset()

  def reset(self) -> None:
    self.shown = False
    self.expanded = False
    self._nearest = math.inf

  def update(self, valid: bool, distance: float, v_ego: float) -> None:
    if not valid or not math.isfinite(distance):
      self.reset()
      return
    self.shown = True
    if distance > self._nearest + NEXT_MANEUVER:
      self.expanded = False
      self._nearest = math.inf
    self._nearest = min(self._nearest, distance)
    # once full it stays so until the next maneuver, also as the car slows down for this one
    self.expanded |= distance <= max(EXPAND_DISTANCE, v_ego * EXPAND_TIME)


def distance_text(meters: float) -> str:
  meters = max(0., meters)
  if ui_state.is_metric and meters >= 9950:
    return f"{round(meters / 1000)} km"
  return format_distance(meters)


def wakes_screen(setting: int, card: NavCardState) -> bool:
  if setting == NavScreenWake.TURNS:
    return card.expanded
  return setting == NavScreenWake.ALWAYS and card.shown


def draw_arrow(x: float, y: float, size: float, angle: float, color: rl.Color) -> None:
  """A turn arrow of about size px, centered: up along the road, then off at angle."""
  thick = size * 0.15
  side = -1 if angle < 0 else 1
  if abs(angle) == 180:  # traffic keeps right in Israel: a U-turn goes left
    points = [(0.22, 0.5), (0.22, -0.15), (0.16, -0.32), (0., -0.4), (-0.16, -0.32), (-0.22, -0.15), (-0.22, 0.2)]
  elif angle == 0:
    points = [(0., 0.5), (0., -0.45)]
  else:
    turn = {45: (0.32, -0.4), 90: (0.42, -0.2), 135: (0.34, 0.22)}[abs(int(angle))]
    corner = {45: (-0.12, 0.05), 90: (-0.28, -0.2), 135: (-0.2, -0.32)}[abs(int(angle))]
    points = [(corner[0] * side, 0.5), (corner[0] * side, corner[1]), (turn[0] * side, turn[1])]

  (x0, y0), (x1, y1) = points[-2:]
  heading = math.atan2(y1 - y0, x1 - x0)
  lines = list(itertools.pairwise(points))
  for barb in (heading + math.radians(140), heading - math.radians(140)):
    lines.append(((x1, y1), (x1 + 0.3 * math.cos(barb), y1 + 0.3 * math.sin(barb))))
  for start, end in lines:
    a, b = (rl.Vector2(x + px * size, y + py * size) for px, py in (start, end))
    rl.draw_line_ex(a, b, thick, color)
    rl.draw_circle_v(a, thick / 2, color)
    rl.draw_circle_v(b, thick / 2, color)


def draw_maneuver(x: float, y: float, size: float, kind: str, modifier: str, color: rl.Color) -> None:
  if kind == 'arrive':
    rl.draw_circle_v(rl.Vector2(x, y - size * 0.15), size * 0.32, color)
    points = [rl.Vector2(x, y + size * 0.5), rl.Vector2(x + size * 0.28, y), rl.Vector2(x - size * 0.28, y)]
    rl.draw_triangle_fan(points, len(points), color)
    rl.draw_circle_v(rl.Vector2(x, y - size * 0.15), size * 0.13, BACKGROUND)
    return
  if kind in ROUNDABOUTS:
    # in from below, around, and out where the route leaves it
    radius, thick = size * 0.22, size * 0.13
    angle = math.radians(ANGLES.get(modifier, 0) - 90)
    rl.draw_ring(rl.Vector2(x, y), radius - thick / 2, radius + thick / 2, 0, 360, 48, DIM)
    rl.draw_line_ex(rl.Vector2(x, y + radius), rl.Vector2(x, y + size * 0.55), thick, color)
    # traffic goes around counterclockwise: from the bottom (90 degrees on the screen) through the right to the exit
    end = math.degrees(angle)
    while end > 90:
      end -= 360
    rl.draw_ring(rl.Vector2(x, y), radius - thick / 2, radius + thick / 2, end, 90, 48, color)
    tip = rl.Vector2(x + math.cos(angle) * size * 0.58, y + math.sin(angle) * size * 0.58)
    rl.draw_line_ex(rl.Vector2(x + math.cos(angle) * radius, y + math.sin(angle) * radius), tip, thick, color)
    for barb in (angle + math.radians(140), angle - math.radians(140)):
      rl.draw_line_ex(tip, rl.Vector2(tip.x + math.cos(barb) * size * 0.24, tip.y + math.sin(barb) * size * 0.24), thick, color)
    rl.draw_circle_v(tip, thick / 2, color)
    return
  draw_arrow(x, y, size, ANGLES.get(modifier, 0), color)


class NavCardRenderer:
  """The route's next maneuver at the top right of the driving screen. It only shows navInstruction: it has no part in driving."""

  def __init__(self):
    self.state = NavCardState()
    self._font_bold = gui_app.font(FontWeight.BOLD)
    self._font = gui_app.font(FontWeight.SEMI_BOLD)
    self._arrival = ""

  def update(self) -> None:
    sm = ui_state.sm
    valid = ui_state.started and sm.valid['navInstruction'] and sm.alive['navInstruction'] and sm['navInstruction'].maneuverType != ''
    self.state.update(valid, sm['navInstruction'].maneuverDistance, sm['carState'].vEgo)
    if not self.state.shown:
      return
    if sm.updated['navInstruction'] or not self._arrival:
      self._arrival = self._arrival_text(sm['navInstruction'].timeRemaining)
    if wakes_screen(ui_state.nav_screen_wake, self.state):
      ui_state.reset_onroad_sleep_timer()

  @staticmethod
  def _arrival_text(seconds: float) -> str:
    source = latest_gps_source(ui_state.sm)
    if source is not None and in_israel(ui_state.sm[source].latitude, ui_state.sm[source].longitude):
      return f"{israel_time(time.time() + max(seconds, 0.)):%H:%M}"  # noqa: TID251
    return f"{max(1, round(seconds / 60))} min"  # the comma doesn't know the local time elsewhere

  def _text(self, text: str, x: float, y: float, size: int, color: rl.Color, max_width: float, right: bool = False, bold: bool = False) -> float:
    """Draw one line, vertically centered on y, from x or up to it (right). Returns its width."""
    font = gui_app.rtl_font() if has_rtl(text) else self._font_bold if bold else self._font
    display = visual_order(text)
    measured = measure_text_cached(font, display, size)
    # shorten in logical order, so the ellipsis ends up at the end of the text for right-to-left names too
    while measured.x > max_width and len(text) > 3:
      text = text[:-1]
      display = visual_order(text.rstrip() + "...")
      measured = measure_text_cached(font, display, size)
    rl.draw_text_ex(font, display, rl.Vector2(x - measured.x if right else x, y - measured.y / 2), size, 0, color)
    return measured.x

  def _draw_arrival(self, x: float, y: float, right: bool) -> None:
    """The time of arrival with its label on the right, as Hebrew reads."""
    label, value = measure_text_cached(gui_app.rtl_font(), visual_order(ARRIVAL_TEXT), LABEL_SIZE).x, measure_text_cached(self._font, self._arrival, 48).x
    left = x - label - value - 16 if right else x
    self._text(self._arrival, left, y, 48, MUTED, value)
    self._text(ARRIVAL_TEXT, left + value + 16, y, LABEL_SIZE, MUTED, label)

  def _draw_lanes(self, lanes, modifier: str, x: float, y: float, width: float) -> None:
    slot = min(LANE_MAX_WIDTH, width / len(lanes))
    left = x + (width - slot * len(lanes)) / 2
    for i, lane in enumerate(lanes):
      center = left + slot * (i + 0.5)
      if lane.active:
        rl.draw_rectangle_rounded(rl.Rectangle(center - slot / 2 + 4, y, slot - 8, LANES_HEIGHT - 15), 0.2, 8, ACTIVE_LANE)
      size = min(66., slot * 0.8)
      middle = y + (LANES_HEIGHT - 15) / 2
      directions = [d for d in map(str, lane.directions) if d in ANGLES]
      active = str(lane.activeDirection)
      if lane.active and active not in ANGLES:  # a direction navInstruction has no name for, such as a U-turn
        active = modifier if modifier in ANGLES else 'straight'
        directions.append(active)
      if not directions:  # unknown: a plain line, not a guess
        rl.draw_line_ex(rl.Vector2(center, middle - size / 2), rl.Vector2(center, middle + size / 2), size * 0.15, DIM)
      for direction in sorted(directions, key=lambda d: d == active):  # the one to take is drawn last, on top
        draw_arrow(center, middle, size, ANGLES[direction], rl.WHITE if lane.active and direction == active else DIM)

  def render(self, rect: rl.Rectangle) -> None:
    if not self.state.shown or not ui_state.nav_card:
      return

    instruction = ui_state.sm['navInstruction']
    full = self.state.expanded
    lanes = list(instruction.lanes)[:MAX_LANES] if full and len(instruction.lanes) > 1 else []
    street = instruction.maneuverPrimaryText.strip() if full else ''
    width = WIDTH if full else SMALL_WIDTH
    height = HEAD_HEIGHT + (STREET_HEIGHT if street else 0) + (LANES_HEIGHT if lanes else 0) + (FOOT_HEIGHT if full else 0)
    dev_ui = DEV_UI_WIDTH if ui_state.developer_ui in (DeveloperUiState.RIGHT, DeveloperUiState.BOTH) else 0
    x, y = rect.x + rect.width - MARGIN - dev_ui - width, rect.y + MARGIN
    rl.draw_rectangle_rounded(rl.Rectangle(x, y, width, height), 70 / min(width, height), 10, BACKGROUND)

    distance = distance_text(instruction.maneuverDistance)
    kind, modifier = instruction.maneuverType, instruction.maneuverModifier
    if not full:
      draw_maneuver(x + 95, y + HEAD_HEIGHT / 2, 110, kind, modifier, ACCENT)
      self._text(distance, x + 185, y + 68, 84, rl.WHITE, width - 185 - 25, bold=True)
      self._draw_arrival(x + 185, y + 143, right=False)
      return

    draw_maneuver(x + 120, y + HEAD_HEIGHT / 2 + 5, 145, kind, modifier, ACCENT)
    self._text(distance, x + 240, y + HEAD_HEIGHT / 2 + 5, 130, rl.WHITE, width - 240 - 25, bold=True)
    y += HEAD_HEIGHT
    if street:
      rtl = has_rtl(street)
      font = gui_app.rtl_font() if rtl else self._font
      large, small = (78, 58) if rtl else (64, 48)
      size = large if measure_text_cached(font, visual_order(street), large).x <= width - 2 * PADDING else small
      self._text(street, x + width - PADDING if rtl else x + PADDING, y + STREET_HEIGHT / 2 - 8, size, rl.WHITE, width - 2 * PADDING, right=rtl)
      y += STREET_HEIGHT
    if lanes:
      self._draw_lanes(lanes, modifier, x + PADDING / 2, y, width - PADDING)
      y += LANES_HEIGHT

    rl.draw_line_ex(rl.Vector2(x + PADDING, y), rl.Vector2(x + width - PADDING, y), 3, LINE)
    center = y + FOOT_HEIGHT / 2
    maneuvers = instruction.allManeuvers
    if len(maneuvers) > 1:
      right = x + width - PADDING
      right -= self._text(THEN_TEXT, right, center, LABEL_SIZE, MUTED, 150, right=True) + 40
      draw_maneuver(right, center, 52, maneuvers[1].type, maneuvers[1].modifier, rl.WHITE)
      self._text(distance_text(maneuvers[1].distance - maneuvers[0].distance), right - 42, center, 48, rl.WHITE, 180, right=True)
      self._draw_arrival(x + PADDING, center, right=False)
    else:
      self._draw_arrival(x + width - PADDING, center, right=True)
