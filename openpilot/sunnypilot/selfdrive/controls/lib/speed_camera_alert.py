"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
import os

import numpy as np

from openpilot.cereal import custom
from openpilot.common.constants import CV
from openpilot.common.gps import get_gps_location_service
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.swaglog import cloudlog
from openpilot.sunnypilot import PARAMS_UPDATE_PERIOD
from openpilot.sunnypilot.selfdrive.controls.lib.roundabout import GPS_DELAY, GPS_MAX_SPEED_ERROR, M_PER_DEG_LAT, M_PER_DEG_LON

DATA_PATH = os.path.join(os.path.dirname(__file__), "speed_cameras_il.csv")

WARN_TIME = 10.0  # s before the camera
WARN_DISTANCE = (150.0, 350.0)  # m
MAX_ANGLE = 35.0  # deg, from the direction the camera watches or the report was made in
MAX_OFFSET = 25.0  # m beside the car's way
OFFSET_SLOPE = 0.08  # and more further ahead: roads bend
OVER_LIMIT = 2.0 * CV.KPH_TO_MS
MIN_SPEED = 5.0  # m/s


def closest_ahead(points: np.ndarray, lat: float, lon: float, bearing: float, v_ego: float, reach: float) -> tuple[int, float] | None:
  """The closest of the points (latitude, longitude, direction of travel, ...) ahead on the car's way, up to reach m, that is
  for the car's direction, and how far it is"""
  x = (points[:, 1] - lon) * M_PER_DEG_LON * math.cos(math.radians(lat))
  y = (points[:, 0] - lat) * M_PER_DEG_LAT
  sin, cos = math.sin(math.radians(bearing)), math.cos(math.radians(bearing))
  forward = x * sin + y * cos - v_ego * GPS_DELAY
  offset = np.abs(x * cos - y * sin)
  angle = np.abs((points[:, 2] - bearing + 180.0) % 360.0 - 180.0)
  found = np.flatnonzero((forward > 0.0) & (forward < reach) & (offset < MAX_OFFSET + OFFSET_SLOPE * forward) & (angle < MAX_ANGLE))
  if len(found) == 0:
    return None
  first = int(found[np.argmin(forward[found])])
  return first, float(forward[first])


class SpeedCameraAlert:
  """Warns before a speed camera that watches the car's direction, when the car is over the limit. The cameras are a list in
  the device: no route, no internet, and nothing is sent. It only warns, and it works without openpilot engaged."""

  def __init__(self, path: str = DATA_PATH):
    self._params = Params()
    self._gps_service = get_gps_location_service(self._params)
    self._path = path
    self._frame = -1
    self._cameras: np.ndarray | None = None
    self.enabled = False
    self._fix_time = 0
    self._alerted: int | None = None

  def _load(self) -> bool:
    if self._cameras is None:
      try:
        self._cameras = np.loadtxt(self._path, delimiter=",", ndmin=2)
      except Exception:
        self._cameras = np.empty((0, 4))
        cloudlog.exception("speed cameras: no list")
    return len(self._cameras) > 0

  def ahead(self, lat: float, lon: float, bearing: float, v_ego: float) -> int | None:
    """The closest camera ahead that watches this direction"""
    assert self._cameras is not None
    found = closest_ahead(self._cameras, lat, lon, bearing, v_ego, float(np.clip(v_ego * WARN_TIME, *WARN_DISTANCE)))
    return None if found is None else found[0]

  def update(self, sm, events_sp) -> None:
    self._frame += 1
    if self._frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self.enabled = self._params.get_bool("SpeedCameraAlert")
    fix_times = getattr(sm, "logMonoTime", None)  # upstream's maneuver tests pass a plain dict: no gps
    if not self.enabled or fix_times is None or not self._load():
      self._alerted = None
      return
    if fix_times[self._gps_service] == self._fix_time:
      return
    self._fix_time = fix_times[self._gps_service]

    gps, v_ego = sm[self._gps_service], sm['carState'].vEgo
    if not gps.hasFix or v_ego < MIN_SPEED or abs(gps.speed - v_ego) > GPS_MAX_SPEED_ERROR:
      return
    camera = self.ahead(gps.latitude, gps.longitude, gps.bearingDeg, v_ego)
    if camera is None or camera == self._alerted:
      return
    assert self._cameras is not None
    limit = self._cameras[camera, 3] * CV.KPH_TO_MS
    if (car_limit := sm['carStateSP'].speedLimit) > 0.0:
      limit = min(limit, car_limit)  # the list's limit may be old
    if v_ego > limit + OVER_LIMIT:
      events_sp.add(custom.OnroadEventSP.EventName.speedCameraAhead)
      self._alerted = camera
