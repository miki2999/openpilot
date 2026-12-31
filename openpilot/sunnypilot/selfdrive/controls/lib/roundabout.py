"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
import os

import numpy as np

from opendbc.car.interfaces import ACCEL_MAX
from openpilot.cereal import custom
from openpilot.common.gps import get_gps_location_service
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.car.cruise import V_CRUISE_UNSET
from openpilot.sunnypilot import PARAMS_UPDATE_PERIOD

# The roundabouts of Israel and the roads into them, up to 200 m before each: from OpenStreetMap, (c) OpenStreetMap
# contributors, under the Open Database License (openstreetmap.org/copyright)
DATA_PATH = os.path.join(os.path.dirname(__file__), "roundabouts_il.dat")

M_PER_DEG_LAT = 110900.0  # in Israel
M_PER_DEG_LON = 111320.0  # on the equator
UNIT = 0.1  # m, of the points

GPS_DELAY = 0.6  # s the fix is old when it comes, measured against the wheels in nine drives
GPS_MAX_SPEED_ERROR = 3.0  # m/s from the wheels: jammed or spoofed
SEARCH_DISTANCE = 260.0  # m
MAX_OFFSET = 10.0  # m from the middle of the road into the roundabout
MAX_ANGLE = math.radians(30.0)  # to it
MAX_JUMP = 10.0  # m, the distance to the roundabout has to go down by what the car drove
CONFIRM_FIXES = 2
LOST_FIXES = 2
MAX_SPEED = 25.0  # m/s, faster than this it is the highway next to the road into the roundabout

# The driver's own 16 passes, 9 to 21 m in radius, came in at 18 to 27 km/h, 22 most of the time
MIN_SPEED = 6.4  # m/s
MAX_ENTRY_SPEED = 11.0  # m/s
LAT_ACCEL = 1.9  # m/s^2, big ones are faster
DECEL = 0.9  # m/s^2, comfortable, without a long crawl to the roundabout
MAX_DECEL = 1.5  # m/s^2, when the roundabout comes up late
JERK = 1.5  # m/s^3
ALERT_DECEL = 0.3  # m/s^2 of slowing
MARGIN = 10.0  # m before the middle of the circle's road: the yield line
LEAVING = 0.6  # of the car's motion is away from the middle
INSIDE = 8.0  # m outside the middle of the circle's road the car is still in the roundabout

# What the car's own computer reports (CarStateSP.roadControlType), with the distance to the yield line
CAR_ROUNDABOUT, CAR_LINE = 13, 22  # shortly before the roundabout it calls the same line just a line
CAR_MAX_DISTANCE = 200.0  # m
CAR_CONFIRM_TIME = 0.5  # s
CAR_LOST_TIME = 1.5  # s, it reports about twice a second
CAR_LINE_DISTANCE = 40.0  # m, closer than this it counts as there also when it isn't reported any more
CAR_HOLD = 20.0  # m past the line: how big the roundabout is isn't known


class Roundabouts:
  def __init__(self, path: str = DATA_PATH):
    with np.load(path) as data:
      self.lat, self.lon = data["lat"] * 1e-7, data["lon"] * 1e-7
      self.radius = data["radius"] * UNIT
      self.arms = data["arms"]  # the first arm of each roundabout, and the end
      self.points = data["points"]  # the first point of each arm, and the end
      self.xy = data["xy"]  # east and north of the middle, toward the roundabout

  def near(self, lat: float, lon: float, distance: float) -> np.ndarray:
    return np.flatnonzero((np.abs(self.lat - lat) < distance / M_PER_DEG_LAT) &
                          (np.abs(self.lon - lon) < distance / (M_PER_DEG_LON * math.cos(math.radians(lat)))))

  def position(self, i: int, lat: float, lon: float) -> tuple[float, float]:
    """East and north of the middle of the roundabout"""
    return ((lon - self.lon[i]) * M_PER_DEG_LON * math.cos(math.radians(self.lat[i])), (lat - self.lat[i]) * M_PER_DEG_LAT)

  def distance(self, i: int, x: float, y: float, bearing: float) -> tuple[float, float] | None:
    """How far off the closest road into the roundabout the car is, and how far along it to the circle"""
    best = None
    for arm in range(self.arms[i], self.arms[i + 1]):
      p = self.xy[self.points[arm]:self.points[arm + 1]] * UNIT
      d = np.diff(p, axis=0)
      length = np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-3)
      along = np.clip(((x - p[:-1, 0]) * d[:, 0] + (y - p[:-1, 1]) * d[:, 1]) / length, 0.0, length)
      off = np.hypot(p[:-1, 0] + d[:, 0] * along / length - x, p[:-1, 1] + d[:, 1] * along / length - y)
      angle = np.abs((np.arctan2(d[:, 0], d[:, 1]) - bearing + math.pi) % (2 * math.pi) - math.pi)
      off = np.where(angle < MAX_ANGLE, off, np.inf)
      s = int(np.argmin(off))
      if off[s] < MAX_OFFSET and (best is None or off[s] < best[0]):
        best = float(off[s]), float(length[s:].sum() - along[s])
    return best


def entry_speed(radius: float) -> float:
  return float(np.clip(math.sqrt(LAT_ACCEL * radius), MIN_SPEED, MAX_ENTRY_SPEED))


class RoundaboutSlowdown:
  """The speed limit for the roundabout ahead, 0 without one. The driving model sees a roundabout late, and drives into it
  too fast. The map knows where they are, with no route: the car has to be on a road into one, heading there, for two GPS
  fixes in a row, and the limit holds until the car leaves the circle."""

  def __init__(self):
    self._params = Params()
    self._frame = -1
    self.enabled = self._params.get_bool("RoundaboutSlowdown")
    self.map: Roundabouts | None = None
    self._failed = False
    if self.enabled:
      self._load()
    self._fix_time = 0
    self.reset()

  def reset(self) -> None:
    self.ahead: int | None = None
    self.distance = 0.0  # m to the circle
    self._fixes = 0
    self._lost = 0
    self.inside = False
    self._inside_left = 0.0  # m the car can still be in the circle for
    self.turn_speed = 0.0
    self.limit = 0.0

  def _load(self) -> bool:
    if self.map is None and not self._failed:
      try:
        self.map = Roundabouts()
      except Exception:
        self._failed = True
        cloudlog.exception("roundabouts: no map")
    return self.map is not None

  def _find(self, lat: float, lon: float, bearing: float) -> tuple[int, float] | None:
    assert self.map is not None
    best = None
    for i in self.map.near(lat, lon, SEARCH_DISTANCE):
      found = self.map.distance(i, *self.map.position(i, lat, lon), bearing)
      if found is not None and (best is None or found[1] < best[1]):
        best = int(i), found[1]
    return best

  def _new_fix(self, gps, v_ego: float) -> None:
    assert self.map is not None
    if not gps.hasFix or abs(gps.speed - v_ego) > GPS_MAX_SPEED_ERROR:
      self._miss()
      return
    # where the car is by now
    bearing = math.radians(gps.bearingDeg)
    lat = gps.latitude + math.cos(bearing) * v_ego * GPS_DELAY / M_PER_DEG_LAT
    lon = gps.longitude + math.sin(bearing) * v_ego * GPS_DELAY / (M_PER_DEG_LON * math.cos(math.radians(gps.latitude)))

    if self.ahead is not None:
      x, y = self.map.position(self.ahead, lat, lon)
      from_circle = math.hypot(x, y) - self.map.radius[self.ahead]
      leaving = x * math.sin(bearing) + y * math.cos(bearing) > LEAVING * math.hypot(x, y)
      if self.inside:
        if from_circle > INSIDE or (from_circle > 0.0 and leaving):
          self.reset()
        return
      if self._fixes >= CONFIRM_FIXES and from_circle < INSIDE / 2:
        self._enter()
        return

    found = self._find(lat, lon, bearing) if v_ego > 1.0 else None
    if found is None:
      if v_ego > 1.0:  # the bearing of a standing car is noise
        self._miss()
      return
    ahead, distance = found
    same = ahead == self.ahead and abs(distance - self.distance) < MAX_JUMP
    if same:
      self._fixes += 1
    elif self._fixes >= CONFIRM_FIXES and self._lost + 1 < LOST_FIXES:
      self._miss()
      return
    else:
      self.reset()
      self._fixes = 1
    self.ahead, self.distance, self._lost = ahead, distance, 0

  def _miss(self) -> None:
    self._lost += 1
    if not self.inside and self._lost >= LOST_FIXES:
      self.reset()

  def _enter(self) -> None:
    assert self.map is not None and self.ahead is not None
    if not self.inside:
      self.inside = True
      self._inside_left = 2 * math.pi * float(self.map.radius[self.ahead]) + 2 * INSIDE

  def update(self, gps, fix_time: int, v_ego: float) -> float:
    self._frame += 1
    if self._frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self.enabled = self._params.get_bool("RoundaboutSlowdown")
    if not self.enabled or not self._load():
      self.reset()
      return 0.0

    if self.ahead is not None:
      self.distance -= v_ego * DT_MDL
      if self._fixes >= CONFIRM_FIXES and self.distance <= 0.0:
        self._enter()
      if self.inside:
        self._inside_left -= v_ego * DT_MDL
        if self._inside_left < 0.0:
          self.reset()
    if fix_time != self._fix_time:
      self._fix_time = fix_time
      self._new_fix(gps, v_ego)

    self.limit = 0.0
    if self.ahead is not None and self._fixes >= CONFIRM_FIXES and (self.inside or v_ego < MAX_SPEED):
      assert self.map is not None
      self.turn_speed = entry_speed(float(self.map.radius[self.ahead]))
      left = 0.0 if self.inside else max(self.distance - MARGIN, 0.0)
      self.limit = math.sqrt(self.turn_speed ** 2 + 2 * DECEL * left)
    return self.limit


class CarRoundabout:
  """The speed limit for the roundabout the car's own computer reports ahead, 0 without one. It needs no GPS, and knows
  roundabouts that aren't on the map: in five hours of recordings it knew all 7 the car drove through, and all 8 it reported
  were there. How big one is it doesn't say, so this takes the usual speed."""

  def __init__(self):
    self.reset()

  def reset(self) -> None:
    self.distance: float | None = None  # m to the yield line, negative past it
    self._seen_time = 0.0
    self._lost_time = 0.0

  def update(self, kind: int, distance: float, v_ego: float) -> float:
    if self.distance is not None:
      self.distance -= v_ego * DT_MDL
      self._lost_time += DT_MDL
    same = self.distance is not None and abs(distance - self.distance) < MAX_JUMP
    if kind == CAR_ROUNDABOUT and distance < CAR_MAX_DISTANCE:
      if not same:
        self.reset()
      self.distance, self._lost_time = distance, 0.0
      self._seen_time += DT_MDL
    elif kind == CAR_LINE and same and distance < CAR_LINE_DISTANCE and self._confirmed:
      self.distance, self._lost_time = distance, 0.0

    if self.distance is not None and (self.distance < -CAR_HOLD or (self._lost_time > CAR_LOST_TIME and self.distance > CAR_LINE_DISTANCE)):
      self.reset()
    if self.distance is None or not self._confirmed or v_ego > MAX_SPEED:
      return 0.0
    return math.sqrt(MIN_SPEED ** 2 + 2 * DECEL * max(self.distance, 0.0))

  @property
  def _confirmed(self) -> bool:
    return self._seen_time >= CAR_CONFIRM_TIME


class RoundaboutController:
  """Slows for the roundabout ahead while openpilot controls the speed: an acceleration candidate, so it only ever slows, and
  an alert when it starts to. The gas overrides it."""

  def __init__(self, CP):
    self.CP = CP
    self.slowdown = RoundaboutSlowdown()
    self.car = CarRoundabout()
    self.gps_service = get_gps_location_service(Params())
    self.v_target = V_CRUISE_UNSET
    self.a_target = 0.0
    self.active = False
    self._alerted = False

  def update(self, sm, long_enabled: bool, long_override: bool, v_ego: float, a_prev: float, events_sp) -> None:
    fix_times = getattr(sm, "logMonoTime", None)  # upstream's maneuver tests pass a plain dict: no gps
    limit = self.slowdown.update(sm[self.gps_service], fix_times[self.gps_service], v_ego) if fix_times is not None else 0.0
    if self.slowdown.enabled:
      car_limit = self.car.update(sm['carStateSP'].roadControlType, sm['carStateSP'].roadControlDistance, v_ego)
    else:
      self.car.reset()
      car_limit = 0.0
    by_car = limit == 0.0 and car_limit > 0.0  # the map knows how big it is, so it goes first
    limit = car_limit if by_car else limit
    turn_speed, inside = (MIN_SPEED, self.car.distance is not None and self.car.distance <= 0.0) if by_car else (self.slowdown.turn_speed, self.slowdown.inside)
    self.active = limit > 0.0 and self.CP.openpilotLongitudinalControl and long_enabled and not long_override
    self.v_target = limit if self.active else V_CRUISE_UNSET
    self._alerted &= limit > 0.0
    if not self.active:
      return
    # follow the profile: its own deceleration and a correction toward it. Only more braking is jerk limited.
    decel = DECEL if limit > turn_speed else 0.0
    a_desired = float(np.clip(limit - v_ego - decel, -MAX_DECEL, ACCEL_MAX))
    self.a_target = max(a_desired, a_prev - JERK * DT_MDL)
    if a_desired < -ALERT_DECEL and not inside and not self._alerted:
      events_sp.add(custom.OnroadEventSP.EventName.roundaboutSlowing)
      self._alerted = True
