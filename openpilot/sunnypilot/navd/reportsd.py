#!/usr/bin/env python3
"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Alerts for what other drivers report ahead: police, an accident, a hazard or a closed road. The reports come from an address
the driver saves on the phone page: none is built in. It is only asked about a wide area, rounded, never about where the car is.
"""
import math
import threading
import time
from urllib.parse import urlsplit

import numpy as np
import requests

import openpilot.cereal.messaging as messaging
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.navigation.helpers import latest_gps_source
from openpilot.sunnypilot.navd.navmap import share_reports
from openpilot.sunnypilot.selfdrive.controls.lib.roundabout import GPS_MAX_SPEED_ERROR
from openpilot.sunnypilot.selfdrive.controls.lib.speed_camera_alert import closest_ahead

POLICE, ACCIDENT, HAZARD, ROAD_CLOSED = 1, 2, 3, 4  # RoadReportsSP.kind
KINDS = {'POLICE': POLICE, 'ACCIDENT': ACCIDENT, 'HAZARD': HAZARD, 'ROAD_CLOSED': ROAD_CLOSED}
MAX_AGE = {POLICE: 3600., ACCIDENT: 3600., HAZARD: 3600., ROAD_CLOSED: 12 * 3600.}  # s: some closures are months old

GRID = 0.05  # deg, about 5 km: the area asked about only moves in these steps
HALF_AREA = 0.08  # deg around the closest step: 5 km or more to every side of the car
PERIOD = 60.  # s between requests
MIN_PERIOD = 20.  # s, when the car enters another area
MAX_PERIOD = 900.  # s, after failures in a row
MAX_RETRIES = 3  # while the server is still collecting an area
MAX_KEPT = 300.  # s the last reports are used for without an answer
TIMEOUT = 10.  # s
MAX_ANSWER = 2_000_000  # bytes
MAX_REPORTS = 2000

WARN_TIME = 15.  # s
WARN_DISTANCE = (200., 500.)  # m
MIN_SPEED = 5.  # m/s
SAME_KIND_TIME = 20.  # s: several drivers report the same thing


def valid_address(address: str) -> bool:
  """An https address with a path at most: the area is added to it"""
  try:
    url = urlsplit(address)
    return len(address) <= 300 and address.isascii() and address.isprintable() and ' ' not in address and url.scheme == 'https' and \
           bool(url.hostname) and '@' not in url.netloc and not url.query and not url.fragment and (url.port is None or url.port > 0)
  except ValueError:
    return False


def area(latitude: float, longitude: float) -> dict[str, str]:
  lat, lon = round(latitude / GRID) * GRID, round(longitude / GRID) * GRID
  return {'left': f'{lon - HALF_AREA:.2f}', 'right': f'{lon + HALF_AREA:.2f}', 'bottom': f'{lat - HALF_AREA:.2f}', 'top': f'{lat + HALF_AREA:.2f}'}


def read_reports(answer) -> tuple[np.ndarray, list[str]]:
  """Latitude, longitude, direction, kind and time (unix s) of each report, and their ids. One that can't be read is left out."""
  rows, ids = [], []
  for report in answer['alerts'][:MAX_REPORTS]:
    try:
      row = [float(report['location']['y']), float(report['location']['x']), float(report['magvar']), KINDS[report['type']],
             float(report['pubMillis']) * 1e-3]
      if all(map(math.isfinite, row)):
        rows.append(row)
        ids.append(str(report['id']))
    except (KeyError, TypeError, ValueError):
      continue
  return np.array(rows).reshape(-1, 5), ids


class ReportSource:
  """Asks for the reports of the area, about once a minute, and less often while there is no answer"""

  def __init__(self, address: str, get=requests.get):
    self._address = address
    self._get = get
    self._area: dict[str, str] | None = None
    self._asked = self._answered = -math.inf
    self._next = -math.inf
    self._failures = self._retries = 0
    self.connected = False
    self._data = read_reports({'alerts': []})  # set at once: fetch() runs in its own thread
    self.answers = 0  # goes up with every answer taken

  def due(self, now: float, wanted: dict[str, str]) -> bool:
    return now >= self._next or (wanted != self._area and self._failures == 0 and now >= self._asked + MIN_PERIOD)

  def fetch(self, now: float, wanted: dict[str, str]) -> None:
    if wanted != self._area:
      self._retries = 0
    self._area, self._asked = wanted, now
    retry_after = 0.
    try:
      # never follow a redirect: the area would go to an address the driver didn't choose
      with self._get(self._address, params=wanted, timeout=TIMEOUT, allow_redirects=False, stream=True,
                     headers={'User-Agent': 'openpilot-road-reports', 'Accept': 'application/json'}) as response:
        try:
          retry_after = min(max(float(response.headers.get('Retry-After', 0.)), 0.), MAX_PERIOD)
        except ValueError:
          pass
        if response.status_code != 200:
          raise ValueError(f'status {response.status_code}')
        body = b''
        for chunk in response.iter_content(65536):
          body += chunk
          if len(body) > MAX_ANSWER:
            raise ValueError('answer too long')
        reports, ids = read_reports(requests.compat.json.loads(body))
        collecting = response.headers.get('X-Cache') == 'MISS' and len(ids) == 0
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
      # not the error itself: it can have the address and the area
      cloudlog.warning(f"reportsd: no answer: {type(e).__name__}")
      self._failures += 1
      self.connected = False
      self._next = now + max(min(PERIOD * 2 ** self._failures, MAX_PERIOD), retry_after)
      return
    self.connected, self._failures = True, 0
    self._next = now + max(PERIOD, retry_after)
    if collecting and self._retries < MAX_RETRIES:
      self._retries += 1
      self._next = now + max(5., retry_after)
      return
    self._retries = 0
    self._answered = now
    self._data = reports, ids
    self.answers += 1

  def reports(self, now: float, clock: float) -> tuple[np.ndarray, list[str]]:
    """The reports that aren't too old, now by the monotonic clock and by the wall clock"""
    reports, ids = self._data
    if now - self._answered > MAX_KEPT:
      return reports[:0], []
    limits = np.array([0.] + [MAX_AGE[k] for k in (POLICE, ACCIDENT, HAZARD, ROAD_CLOSED)])
    keep = np.flatnonzero(clock - reports[:, 4] < limits[reports[:, 3].astype(int)])
    return reports[keep], [ids[i] for i in keep]


class ReportAlerts:
  """Which report ahead to warn about: each one once"""

  def __init__(self):
    self.count = 0
    self.kind = 0
    self.distance = 0.
    self._seen: set[str] = set()
    self._last = dict.fromkeys(MAX_AGE, -math.inf)

  def update(self, now: float, reports: np.ndarray, ids: list[str], latitude: float, longitude: float, bearing: float, v_ego: float) -> bool:
    if v_ego < MIN_SPEED or not ids:
      return False
    fresh = [i for i, name in enumerate(ids) if name not in self._seen]
    found = closest_ahead(reports[fresh], latitude, longitude, bearing, v_ego, float(np.clip(v_ego * WARN_TIME, *WARN_DISTANCE)))
    if found is None:
      return False
    report = fresh[found[0]]
    self._seen.add(ids[report])
    kind = int(reports[report, 3])
    repeated = now - self._last[kind] < SAME_KIND_TIME
    self._last[kind] = now
    if repeated:
      return False
    self.count, self.kind, self.distance = self.count + 1, kind, found[1]
    return True


def main():
  address = Params().get("RoadReportsAddress") or ''
  source = ReportSource(address) if valid_address(address) else None
  if source is None:
    cloudlog.error("reportsd: the saved address isn't valid")
  alerts = ReportAlerts()
  sm = messaging.SubMaster(['gpsLocation', 'gpsLocationExternal', 'carState'])
  pm = messaging.PubMaster(['roadReportsSP'])
  rk = Ratekeeper(1., print_delay_threshold=None)
  worker: threading.Thread | None = None
  shared = 0  # the answers written for the map page

  while True:
    sm.update(0)
    now, count = time.monotonic(), 0
    service = latest_gps_source(sm)
    if source is not None and service is not None:
      gps, v_ego = sm[service], sm['carState'].vEgo
      wanted = area(gps.latitude, gps.longitude)
      if (worker is None or not worker.is_alive()) and source.due(now, wanted):
        worker = threading.Thread(target=source.fetch, args=(now, wanted), daemon=True)
        worker.start()
      reports, ids = source.reports(now, time.time())  # noqa: TID251
      if source.answers != shared:
        shared = source.answers
        share_reports(reports, time.time())  # noqa: TID251
      count = len(ids)
      if abs(gps.speed - v_ego) < GPS_MAX_SPEED_ERROR:
        alerts.update(now, reports, ids, gps.latitude, gps.longitude, gps.bearingDeg, v_ego)

    msg = messaging.new_message('roadReportsSP', valid=True)
    msg.roadReportsSP.alertCount = alerts.count
    msg.roadReportsSP.kind = alerts.kind
    msg.roadReportsSP.distance = alerts.distance
    msg.roadReportsSP.reports = min(count, 65535)
    msg.roadReportsSP.connected = source is not None and source.connected
    pm.send('roadReportsSP', msg)
    rk.keep_time()


if __name__ == "__main__":
  main()
