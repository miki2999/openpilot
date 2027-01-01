"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import gzip
import http.client
import json
import os
import shutil
import tempfile
import threading
import time
from types import SimpleNamespace

import numpy as np

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.navd.navmap import ASSETS, FILES, LIBRARY, MAX_REPORTS, REPORTS_KEPT, NavMap, share_reports
from openpilot.sunnypilot.navd.navmappage import MAP_PAGE
from openpilot.sunnypilot.navd.navupdate import page_code
from openpilot.sunnypilot.navd.navweb import NavWeb, Server, make_handler
from openpilot.sunnypilot.navd.reportsd import ACCIDENT, POLICE, ROAD_CLOSED

LAT, LON = 31.0, 34.5  # an empty place
PLACE = {'latitude': LAT + 0.1, 'longitude': LON, 'place_name': 'שם'}


class SM(SimpleNamespace):
  def __getitem__(self, service):
    return self.data[service]


def route_message(*points):
  return SimpleNamespace(coordinates=[SimpleNamespace(latitude=lat, longitude=lon) for lat, lon in points])


def drive(route=None, fix=True):
  gps = SimpleNamespace(latitude=LAT, longitude=LON, bearingDeg=90., speed=20.)
  return SM(updated={'navRoute': route is not None}, data={'gpsLocation': gps, 'navRoute': route}), 'gpsLocation' if fix else None


class TestNavMap(OpenpilotTestCase):
  def setup_method(self):
    self.params = Params()
    folder = tempfile.mkdtemp()
    self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
    self.file = os.path.join(folder, 'reports.json')
    self.last = None
    self.map = NavMap(self.params, lambda cookies: cookies == 'yes', lambda: self.last, reports_file=self.file)

  def state(self, instruction=None):
    return self.map.get(NavMap.STATE, 'yes', instruction)[1]

  def test_nothing_without_pairing(self):
    self.params.put("NavDestination", PLACE, block=True)
    self.map.update(*drive(route_message((LAT, LON), (LAT + 0.1, LON))))
    for path in NavMap.PATHS:
      assert self.map.get(path, None, {'text': 'x'}) == (200, {'paired': False})

  def test_position(self):
    assert self.state()['position'] is None
    self.last = (LAT + 1, LON)
    assert self.state()['position'] == {'latitude': LAT + 1, 'longitude': LON, 'live': False}  # parked: the last fix saved
    self.map.update(*drive())
    assert self.state()['position'] == {'latitude': LAT, 'longitude': LON, 'bearing': 90., 'speed': 20., 'live': True}
    self.map.update(*drive(fix=False))
    assert self.state()['position']['live'] is False

  def test_route_only_with_a_destination(self):
    instruction = {'text': 'Turn right'}
    self.map.update(*drive(route_message((LAT, LON), (LAT + 0.1, LON))))
    assert self.state(instruction) | {'position': None} == {'paired': True, 'position': None, 'destination': None, 'instruction': None,
                                                             'route': 0, 'reports': 0, 'isMetric': False}
    assert self.map.get(NavMap.ROUTE, 'yes', None)[1] == {'id': 0, 'coordinates': []}
    self.params.put("NavDestination", PLACE, block=True)
    state = self.state(instruction)
    assert state['destination'] == {'latitude': LAT + 0.1, 'longitude': LON, 'name': 'שם'} and state['instruction'] == instruction
    route = self.map.get(NavMap.ROUTE, 'yes', None)[1]
    assert route['id'] == state['route'] > 0 and np.allclose(route['coordinates'], [[LON, LAT], [LON, LAT + 0.1]])

  def test_route_changes_only_when_it_differs(self):
    self.params.put("NavDestination", PLACE, block=True)
    for _ in range(3):  # navd sends the same route again every few seconds
      self.map.update(*drive(route_message((LAT, LON), (LAT + 0.1, LON))))
    first = self.state()['route']
    self.map.update(*drive())
    assert self.state()['route'] == first
    self.map.update(*drive(route_message((LAT, LON), (LAT + 0.2, LON))))
    assert self.state()['route'] == first + 1
    self.map.update(*drive(route_message()))  # the route is gone
    assert self.map.get(NavMap.ROUTE, 'yes', None)[1]['coordinates'] == []

  def reports(self, *rows, written=None):
    share_reports(np.array(rows, dtype=float).reshape(-1, 5), time.time() if written is None else written, self.file)  # noqa: TID251
    self.map.reports_checked = 0.
    state = self.state()
    return state['reports'], self.map.get(NavMap.REPORTS, 'yes', None)[1]

  def test_reports(self):
    assert self.state()['reports'] == 0 and self.map.get(NavMap.REPORTS, 'yes', None)[1]['reports'] == []  # reportsd never ran
    now = time.time()  # noqa: TID251
    first, found = self.reports([LAT, LON, 0., POLICE, now - 600], [LAT + 0.01, LON, 90., ACCIDENT, now - 7200],
                                [LAT, LON + 0.01, 0., ROAD_CLOSED, now - 7200])
    assert first > 0 and found['id'] == first
    assert [r[:3] for r in found['reports']] == [[LAT, LON, POLICE], [LAT, LON + 0.01, ROAD_CLOSED]]  # an accident is old after an hour
    assert 595 <= found['reports'][0][3] <= 605
    second, found = self.reports([LAT, LON, 0., POLICE, now - 60])
    assert second > first and len(found['reports']) == 1

  def test_reports_from_an_earlier_drive_are_dropped(self):
    now = time.time()  # noqa: TID251
    shown, found = self.reports([LAT, LON, 0., POLICE, now - 60], written=now - REPORTS_KEPT - 1)
    assert shown == 0 and found['reports'] == []

  def test_an_unreadable_reports_file(self):
    with open(self.file, 'w') as f:
      f.write('{"time": ')
    self.map.reports_checked = 0.
    assert self.state()['reports'] == 0

  def test_the_closest_reports(self):
    now = time.time()  # noqa: TID251
    self.map.update(*drive())
    _, found = self.reports(*[[LAT + 0.001 * i, LON, 0., POLICE, now - 60] for i in range(MAX_REPORTS + 50)][::-1])
    assert len(found['reports']) == MAX_REPORTS and max(r[0] for r in found['reports']) < LAT + 0.001 * MAX_REPORTS

  def test_cameras(self):
    cameras = self.map.get(NavMap.CAMERAS, 'yes', None)[1]['cameras']
    assert len(cameras) > 100 and all(len(c) == 4 and 29 < c[0] < 34 and 34 < c[1] < 36 and 0 <= c[2] <= 360 and 30 <= c[3] <= 130 for c in cameras)
    assert NavMap(self.params, lambda _: True, lambda: None, cameras_path='/nowhere').get(NavMap.CAMERAS, 'yes', None)[1] == {'cameras': []}

  def test_only_the_library_files(self):
    for name, kind in FILES.items():
      found = self.map.file(f'{LIBRARY}{name}?v=1')
      with open(os.path.join(ASSETS, name), 'rb') as f:
        assert found is not None and gzip.decompress(found[0]) == f.read() and found[1] == kind
    for path in ('/map/lib-6.23.1/../navmap.py', f'{LIBRARY}LICENSE.txt', f'{LIBRARY}', '/map/lib-1.0.0/maplibre-gl.mjs', f'/x{LIBRARY}maplibre-gl.mjs'):
      assert self.map.file(path) is None
    assert os.path.exists(os.path.join(ASSETS, 'LICENSE.txt'))  # the library's license stays with it


class TestMapPage(OpenpilotTestCase):
  def setup_method(self):
    self.params = Params()
    self.navweb = NavWeb(self.params)
    self.server = Server(('127.0.0.1', 0), make_handler(self.navweb))
    threading.Thread(target=self.server.serve_forever, daemon=True).start()
    self.addCleanup(self.server.server_close)
    self.addCleanup(self.server.shutdown)
    self.cookie = None

  def call(self, path, body=None, headers=None):
    connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
    sent = {'Content-Type': 'application/json'} | ({'Cookie': self.cookie} if self.cookie else {}) | (headers or {})
    connection.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), sent)
    response = connection.getresponse()
    cookie = response.getheader('Set-Cookie')
    if cookie:
      self.cookie = cookie.split(';')[0]
    return response, response.read()

  def test_page_and_library(self):
    response, body = self.call('/map')
    assert response.status == 200 and body.decode() == MAP_PAGE and response.getheader('Cache-Control') == 'no-store'
    assert f"import('{LIBRARY}maplibre-gl.mjs')" in MAP_PAGE and '__LIBRARY__' not in MAP_PAGE
    response, body = self.call(f'{LIBRARY}maplibre-gl-worker.mjs?v=6.23.1', headers={'Accept-Encoding': 'gzip, deflate'})
    assert response.status == 200 and response.getheader('Content-Encoding') == 'gzip' and 'immutable' in response.getheader('Cache-Control')
    assert response.getheader('Content-Type').startswith('text/javascript') and len(gzip.decompress(body)) > 100_000
    assert self.call(f'{LIBRARY}maplibre-gl.css')[0].status == 406  # without gzip
    assert self.call(f'{LIBRARY}navmap.py', headers={'Accept-Encoding': 'gzip'})[0].status == 404

  def test_the_position_is_for_a_paired_browser(self):
    self.params.put("NavDestination", PLACE, block=True)
    self.navweb.map.update(*drive(route_message((LAT, LON), (LAT + 0.1, LON))))
    for path in NavMap.PATHS:
      assert json.loads(self.call(path)[1]) == {'paired': False}
    assert self.call('/api/pair', {'code': page_code(self.params)})[0].status == 200
    state = json.loads(self.call('/api/map')[1])
    assert state['paired'] and state['position']['latitude'] == LAT and state['route'] > 0
    assert len(json.loads(self.call('/api/map/route')[1])['coordinates']) == 2
    assert len(json.loads(self.call('/api/map/cameras')[1])['cameras']) > 100
