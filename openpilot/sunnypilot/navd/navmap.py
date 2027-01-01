"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

What the map page shows: where the car is, its route, the speed cameras and what other drivers report. All of it says where
the car is, so only a browser paired with the code on the comma's screen gets it. The map's picture itself comes to the browser
from a public map server, which sees the area shown.
"""
import gzip
import json
import os
import threading
import time

import numpy as np

from openpilot.common.hardware.hw import Paths
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog

ASSETS = os.path.join(os.path.dirname(__file__), 'assets', 'map')
LIBRARY = '/map/lib-6.23.1/'  # MapLibre GL JS, with its version: browsers keep these files
FILES = {'maplibre-gl.mjs': 'text/javascript; charset=utf-8', 'maplibre-gl-worker.mjs': 'text/javascript; charset=utf-8',
         'maplibre-gl.css': 'text/css; charset=utf-8'}
CAMERAS_PATH = os.path.join(os.path.dirname(__file__), '..', 'selfdrive', 'controls', 'lib', 'speed_cameras_il.csv')
REPORTS_FILE = 'road_reports.json'  # reportsd writes it to memory for this page
REPORTS_CHECK = 5.  # s between looks at it
REPORTS_KEPT = 420.  # s the file is shown for: reportsd writes it about once a minute
MAX_REPORTS = 400  # the closest to the car
MAX_REPORT_AGE = {1: 3600., 2: 3600., 3: 3600., 4: 12 * 3600.}  # s by kind, as reportsd warns


def reports_path() -> str:
  return os.path.join(Paths.shm_path(), REPORTS_FILE)


def share_reports(reports: np.ndarray, clock: float, path: str | None = None) -> None:
  """reportsd's reports (latitude, longitude, direction, kind, unix time), written whole for the map page"""
  path = reports_path() if path is None else path
  try:
    with open(path + '.tmp', 'w') as f:
      json.dump({'time': clock, 'reports': [[round(r[0], 5), round(r[1], 5), int(r[3]), round(r[4])] for r in reports.tolist()]}, f)
    os.replace(path + '.tmp', path)
  except OSError:
    cloudlog.exception("reportsd: the reports for the map weren't written")


class NavMap:
  STATE, ROUTE, REPORTS, CAMERAS = '/api/map', '/api/map/route', '/api/map/reports', '/api/map/cameras'
  PATHS = (STATE, ROUTE, REPORTS, CAMERAS)

  def __init__(self, params: Params, paired, last_position, cameras_path: str = CAMERAS_PATH, reports_file: str | None = None):
    self.params = params
    self.paired = paired
    self.last_position = last_position  # () -> (latitude, longitude) of the last fix saved, else None
    self.cameras_path = cameras_path
    self.reports_file = reports_file
    self.lock = threading.Lock()
    self.position: dict | None = None
    self.route: list[list[float]] = []  # longitude, latitude
    self.route_id = 0
    self.cameras: list[list[float]] | None = None
    self.reports: list[list[float]] = []  # latitude, longitude, kind, unix time
    self.reports_id = 0
    self.reports_time = 0.  # unix s, when reportsd wrote them
    self.reports_stamp: tuple[int, int, int] | None = None  # of the file read last
    self.reports_checked = 0.
    self.files: dict[str, bytes] = {}

  def update(self, sm, source: str | None) -> None:
    position = None
    if source is not None:
      gps = sm[source]
      position = {'latitude': gps.latitude, 'longitude': gps.longitude, 'bearing': gps.bearingDeg, 'speed': gps.speed, 'live': True}
    route = None
    if sm.updated['navRoute']:  # navd sends it again every few seconds, and empty when the route is gone
      route = [[round(c.longitude, 6), round(c.latitude, 6)] for c in sm['navRoute'].coordinates]
    with self.lock:
      self.position = position
      if route is not None and route != self.route:
        self.route = route
        self.route_id += 1

  def destination(self) -> dict | None:
    try:
      place = self.params.get("NavDestination")
      return {'latitude': float(place['latitude']), 'longitude': float(place['longitude']), 'name': str(place.get('place_name', ''))}
    except Exception:  # none, or unreadable
      return None

  def read_reports(self) -> None:
    """Takes reportsd's reports when the file changed, and drops them once it's old: reportsd only runs while driving."""
    now = time.monotonic()
    with self.lock:
      if now < self.reports_checked + REPORTS_CHECK:
        return
      self.reports_checked = now
    path = reports_path() if self.reports_file is None else self.reports_file
    reports: list[list[float]] = []
    written = 0.
    try:
      found = os.stat(path)
      # the time alone only changes every few ms, and every write makes another file
      stamp: tuple[int, int, int] | None = (found.st_mtime_ns, found.st_ino, found.st_size)
      if stamp == self.reports_stamp:
        reports, written = self.reports, self.reports_time
      else:
        with open(path) as f:
          data = json.load(f)
        written = float(data['time'])
        reports = [[float(lat), float(lon), int(kind), float(then)] for lat, lon, kind, then in data['reports'] if int(kind) in MAX_REPORT_AGE]
    except (OSError, ValueError, KeyError, TypeError):  # no file: reportsd hasn't run. Unreadable: the next one is whole
      stamp = None
    if time.time() - written > REPORTS_KEPT:  # noqa: TID251
      reports = []
    with self.lock:
      if stamp != self.reports_stamp or len(reports) != len(self.reports):
        self.reports_id += 1
      self.reports, self.reports_time, self.reports_stamp = reports, written, stamp

  def state(self, instruction: dict | None) -> dict:
    self.read_reports()
    destination = self.destination()
    with self.lock:
      position, route_id, reports_id, reports = self.position, self.route_id, self.reports_id, len(self.reports)
    if position is None:
      last = self.last_position()
      position = None if last is None else {'latitude': last[0], 'longitude': last[1], 'live': False}
    # a route from before the destination was cleared may still be the last one navd sent
    return {'paired': True, 'position': position, 'destination': destination, 'instruction': instruction if destination else None,
            'route': route_id if destination else 0, 'reports': reports_id if reports else 0, 'isMetric': self.params.get_bool("IsMetric")}

  def near_reports(self) -> list[list[float]]:
    """The reports closest to the car: latitude, longitude, kind, and how many seconds ago"""
    with self.lock:
      position, reports = self.position, self.reports
    clock = time.time()  # noqa: TID251
    fresh = [r for r in reports if clock - r[3] < MAX_REPORT_AGE[int(r[2])]]
    if position is not None and len(fresh) > MAX_REPORTS:
      fresh.sort(key=lambda r: (r[0] - position['latitude']) ** 2 + (r[1] - position['longitude']) ** 2)
    return [[r[0], r[1], int(r[2]), max(round(clock - r[3]), 0)] for r in fresh[:MAX_REPORTS]]

  def read_cameras(self) -> list[list[float]]:
    if self.cameras is None:
      try:
        self.cameras = np.loadtxt(self.cameras_path, delimiter=",", ndmin=2)[:, :4].tolist()
      except Exception:
        cloudlog.exception("navweb: no speed camera list for the map")
        self.cameras = []
    return self.cameras

  def get(self, path: str, cookies: str | None, instruction: dict | None) -> tuple[int, dict]:
    if not self.paired(cookies):
      return 200, {'paired': False}
    if path == self.STATE:
      return 200, self.state(instruction)
    if path == self.CAMERAS:
      return 200, {'cameras': self.read_cameras()}
    if path == self.REPORTS:
      with self.lock:
        reports_id = self.reports_id
      return 200, {'id': reports_id, 'reports': self.near_reports()}
    with self.lock:
      route_id, route = self.route_id, self.route
    return 200, {'id': route_id, 'coordinates': route} if self.destination() else {'id': 0, 'coordinates': []}

  def file(self, path: str) -> tuple[bytes, str] | None:
    """One of the map library's files, compressed, and its type, else None. Only the names in FILES are ever opened."""
    name = path.partition('?')[0].removeprefix(LIBRARY)
    if not path.startswith(LIBRARY) or name not in FILES:
      return None
    with self.lock:
      if name not in self.files:
        try:
          with open(os.path.join(ASSETS, name), 'rb') as f:
            self.files[name] = gzip.compress(f.read(), 6)
        except OSError:
          cloudlog.exception("navweb: a file of the map library is missing")
          return None
      return self.files[name], FILES[name]
