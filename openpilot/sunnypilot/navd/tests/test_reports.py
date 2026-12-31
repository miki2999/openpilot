"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import http.client
import json
import threading
from types import SimpleNamespace

import numpy as np
import requests

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.navd.navreports import BAD_ADDRESS
from openpilot.sunnypilot.navd.navupdate import NOT_PAIRED, page_code
from openpilot.sunnypilot.navd.navweb import NavWeb, Server, make_handler
from openpilot.sunnypilot.navd.reportsd import ACCIDENT, HALF_AREA, HAZARD, MAX_PERIOD, PERIOD, POLICE, ROAD_CLOSED, ReportAlerts, ReportSource, \
  area, read_reports, valid_address
from openpilot.sunnypilot.selfdrive.controls.lib.road_report_alert import EVENTS, RoadReportAlert
from openpilot.sunnypilot.selfdrive.controls.lib.roundabout import M_PER_DEG_LAT

ADDRESS = 'https://reports.example/api'
LAT, LON = 31.0, 34.5  # an empty place
CLOCK = 1.8e9


def report(name='a', kind='POLICE', ahead=0., direction=0., minutes=5.):
  return {'id': name, 'type': kind, 'location': {'x': LON, 'y': LAT + ahead / M_PER_DEG_LAT}, 'magvar': direction, 'pubMillis': (CLOCK - minutes * 60) * 1e3}


class Answer:
  def __init__(self, alerts=(), status=200, headers=None, body=None):
    self.status_code, self.headers = status, headers or {}
    self.body = json.dumps({'alerts': list(alerts)}).encode() if body is None else body

  def __enter__(self):
    return self

  def __exit__(self, *_):
    pass

  def iter_content(self, size):
    for i in range(0, len(self.body), size):
      yield self.body[i:i + size]


class TestReportSource(OpenpilotTestCase):
  def setup_method(self):
    self.asked = []
    self.answer = Answer([report()])
    self.source = ReportSource(ADDRESS, self.get)

  def get(self, url, **kwargs):
    self.asked.append((url, kwargs))
    if isinstance(self.answer, Exception):
      raise self.answer
    return self.answer

  def step(self, now, wanted=None):
    wanted = area(LAT, LON) if wanted is None else wanted
    if self.source.due(now, wanted):
      self.source.fetch(now, wanted)
    return self.source.reports(now, CLOCK)[1]

  def test_once_a_minute(self):
    for t in range(300):
      assert self.step(float(t)) == ['a']
    assert len(self.asked) == 5
    url, kwargs = self.asked[0]
    assert url == ADDRESS and kwargs['allow_redirects'] is False and kwargs['timeout']

  def test_only_a_rounded_area_is_sent(self):
    wanted = area(31.01234567, 34.51234567)
    assert wanted == area(31.0199, 34.4951) == {'left': '34.42', 'right': '34.58', 'bottom': '30.92', 'top': '31.08'}
    for lat, lon in np.random.default_rng(0).uniform((29.5, 34.3), (33.3, 35.8), (200, 2)):
      box = {k: float(v) for k, v in area(lat, lon).items()}
      margin = min(lat - box['bottom'], box['top'] - lat, lon - box['left'], box['right'] - lon)
      assert margin > HALF_AREA - 0.031  # over 4 km

  def test_another_area(self):
    self.step(0.)
    self.step(5., area(LAT + 0.1, LON))
    assert len(self.asked) == 1
    self.step(21., area(LAT + 0.1, LON))
    assert len(self.asked) == 2

  def test_failures_ask_less_and_less(self):
    self.step(0.)
    for self.answer in (requests.ConnectionError(), Answer(status=403), Answer(status=302), Answer(body=b'<html>'), Answer(body=b'[]'),
                        Answer(body=b'{"alerts": 3}'), Answer(body=b' ' * 3_000_000)):
      source = self.source = ReportSource(ADDRESS, self.get)
      self.asked.clear()
      for t in range(3600):
        self.step(float(t), area(LAT + t * 0.001, LON))
      assert len(self.asked) <= 8 and not source.connected
    self.answer = Answer([report()])
    self.step(3600. + MAX_PERIOD)
    assert self.source.connected

  def test_waits_as_long_as_the_server_says(self):
    self.answer = Answer(status=429, headers={'Retry-After': '400'})
    for t in range(399):
      self.step(float(t))
    assert len(self.asked) == 1

  def test_a_server_that_is_still_collecting(self):
    self.answer = Answer(headers={'X-Cache': 'MISS', 'Retry-After': '2'})
    for t in range(int(PERIOD)):
      self.step(float(t))
    assert len(self.asked) == 4

  def test_old_reports(self):
    self.answer = Answer([report('new'), report('old', minutes=61), report('closed', 'ROAD_CLOSED', minutes=600), report('months', 'ROAD_CLOSED', minutes=1e5)])
    assert self.step(0.) == ['new', 'closed']
    self.answer = requests.ConnectionError()
    assert self.step(200.) and self.step(301.) == []

  def test_bad_reports_are_left_out(self):
    bad = [None, 3, {}, report('jam', 'JAM'), report() | {'magvar': None}, report() | {'location': 1}, report() | {'magvar': float('nan')}]
    rows, ids = read_reports({'alerts': [*bad, report('good')]})
    assert ids == ['good'] and rows.shape == (1, 5)
    assert read_reports({'alerts': []})[0].shape == (0, 5)

  def test_addresses(self):
    for good in (ADDRESS, 'https://a.example', 'https://a.example:8443/x/y'):
      assert valid_address(good)
    for bad in ('', 'http://a.example/', 'a.example', 'https://', 'https://u:p@a.example/', 'https://a.example/?a=1', 'https://a.example/#x', 'https://a.example:x/',
                'https://a .example', 'file:///etc/passwd', 'https://a.example/' + 'x' * 300, 'https://[', 'https://a.example/\n'):
      assert not valid_address(bad), bad


class TestReportAlerts(OpenpilotTestCase):
  def drive(self, *reports, v=25.):
    alerts, given = ReportAlerts(), []
    rows, ids = read_reports({'alerts': list(reports)})
    for t in range(int(1500 / v)):
      y = -1000. + v * t
      if alerts.update(float(t), rows, ids, LAT + y / M_PER_DEG_LAT, LON, 0., v):
        given.append((alerts.kind, -y))
      assert alerts.count == len(given)
    return given

  def test_each_kind_once(self):
    for name, kind in (('POLICE', POLICE), ('ACCIDENT', ACCIDENT), ('HAZARD', HAZARD), ('ROAD_CLOSED', ROAD_CLOSED)):
      given = self.drive(report(kind=name))
      assert len(given) == 1 and given[0][0] == kind and 330 < given[0][1] < 420

  def test_same_thing_reported_twice(self):
    assert len(self.drive(report('a'), report('b', ahead=60.), report('c', ahead=120.))) == 1
    assert len(self.drive(report('a', ahead=-300.), report('b', 'ACCIDENT', ahead=60.))) == 2

  def test_other_direction_or_none(self):
    assert self.drive(report(direction=180.)) == [] and self.drive(report(direction=90.)) == [] and self.drive() == []

  def test_slow(self):
    assert self.drive(report(), v=3.) == []


class TestRoadReportAlert(OpenpilotTestCase):
  def test_events(self):
    alert, events = RoadReportAlert(), []

    def step(count, kind, updated=True):
      class SM(dict):
        logMonoTime: dict = {}
      sm = SM(roadReportsSP=SimpleNamespace(alertCount=count, kind=kind))
      sm.updated = {'roadReportsSP': updated}
      alert.update(sm, SimpleNamespace(add=events.append))
      return len(events)
    assert step(3, 1) == 0  # from before
    assert step(4, 1, updated=False) == 0
    assert step(4, 1) == 1 and step(4, 1) == 1
    assert step(5, 9) == 1  # unknown
    assert step(0, 0) == 1 and step(1, 2) == 2  # reportsd started again
    assert events == [EVENTS[1], EVENTS[2]]


class TestPage(OpenpilotTestCase):
  def setup_method(self):
    self.params = Params()
    self.server = Server(('127.0.0.1', 0), make_handler(NavWeb(self.params)))
    threading.Thread(target=self.server.serve_forever, daemon=True).start()
    self.addCleanup(self.server.server_close)
    self.addCleanup(self.server.shutdown)
    self.cookie = None

  def call(self, path, body=None):
    connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
    headers = {'Content-Type': 'application/json'} | ({'Cookie': self.cookie} if self.cookie else {})
    connection.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), headers)
    response = connection.getresponse()
    if response.getheader('Set-Cookie'):
      self.cookie = response.getheader('Set-Cookie').split(';')[0]
    return response.status, json.loads(response.read())

  def test_only_a_paired_browser_sets_the_address(self):
    assert self.call('/api/reports') == (200, {'paired': False})
    assert self.call('/api/reports', {'address': ADDRESS}) == (401, {'error': NOT_PAIRED})
    assert not self.params.get("RoadReportsAddress")
    assert self.call('/api/pair', {'code': page_code(self.params)})[0] == 200
    for bad in ('http://a.example', 5, None, {}):
      assert self.call('/api/reports', {'address': bad}) == (400, {'error': BAD_ADDRESS})
    status, state = self.call('/api/reports', {'address': f' {ADDRESS} '})
    assert status == 200 and state == {'paired': True, 'enabled': False, 'host': 'reports.example', 'live': None}
    assert self.params.get("RoadReportsAddress") == ADDRESS
    assert self.call('/api/reports', {'address': ''})[1]['host'] == ''
    assert not self.params.get("RoadReportsAddress")

  def test_nothing_is_built_in(self):
    assert not Params().get("RoadReportsAddress") and not Params().get_bool("RoadReports")
