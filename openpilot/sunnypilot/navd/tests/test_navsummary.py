"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

"""
import os
import tempfile
import time
from unittest.mock import patch

import zstandard

import openpilot.cereal.messaging as messaging
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.navd import navsummary
from openpilot.sunnypilot.navd.navsummary import NO_DRIVE, PATH, NavSummary, Summary

ROUTE = '0000000b--5b91fe1788'


def message(service: str, at: float, valid: bool = True, **fields):
  msg = messaging.new_message(service, valid=valid)
  msg.logMonoTime = int(at * 1e9)
  for name, value in fields.items():
    target, _, last = name.rpartition('__')
    struct = getattr(msg, service)
    for part in filter(None, target.split('__')):
      struct = getattr(struct, part)
    setattr(struct, last, value)
  return msg


def within(spans, t: float) -> bool:
  return any(a <= t < b for a, b in spans)


def minute(start: float, seconds: int = 60, v: float = 20., lat: bool = True, long: bool = True, brake=(), gas=()) -> list:
  """A car at a steady speed, ten messages a second, as in a qlog. brake and gas: (from, to) seconds into it."""
  out = []
  for i in range(seconds * 10):
    at = start + i / 10
    out.append(message('carControl', at, latActive=lat, longActive=long))
    out.append(message('carState', at, vEgo=v, brakePressed=within(brake, i / 10), gasPressed=within(gas, i / 10)))
  return out


class TestSummary(OpenpilotTestCase):
  def summarize(self, messages) -> dict:
    summary = Summary()
    for msg in sorted(messages, key=lambda m: m.logMonoTime):
      summary.add(msg.as_reader())
    return summary.result()

  def test_distance_and_shares(self):
    result = self.summarize(minute(0.) + minute(60., lat=False, long=False) + minute(120., v=0.))
    assert abs(result['km'] - 2.4) <= 0.1 and result['minutes'] == 2
    assert result['steering'] == 50 and result['speed'] == 50

  def test_a_hole_in_the_recording_is_not_driving(self):
    result = self.summarize(minute(0.) + minute(600.))
    assert result['minutes'] == 2 and abs(result['km'] - 2.4) <= 0.1

  def test_counts_presses_that_start_while_the_system_holds_the_speed(self):
    brake, gas = [(10., 12.)], [(30., 30.5), (40., 40.1)]
    result = self.summarize(minute(0., brake=brake, gas=gas))
    assert result['brake'] == 1 and result['gas'] == 2
    result = self.summarize(minute(0., long=False, brake=brake, gas=gas))
    assert result['brake'] == 0 and result['gas'] == 0

  def test_steering_lost_on_the_move_only(self):
    result = self.summarize(minute(0.) + minute(60., lat=False) + minute(120.) + minute(180., v=1.) + minute(240., v=1., lat=False))
    assert result['steeringLost'] == 1

  def test_hard_braking_by_the_system_once_per_episode(self):
    hard = [message('carControl', at, latActive=True, longActive=True, actuators__accel=-3.) for at in (10.02, 10.5, 11., 30.02)]
    assert self.summarize(minute(0.) + hard)['hardBrake'] == 2
    off = [message('carControl', 10.02, latActive=True, longActive=False, actuators__accel=-3.)]
    assert self.summarize(minute(0.) + off)['hardBrake'] == 0

  def test_alerts_count_once_while_they_last(self):
    def events(at, *names):
      msg = messaging.new_message('onroadEventsSP')
      msg.logMonoTime = int(at * 1e9)
      msg.onroadEventsSP.events = [{'name': name} for name in names]
      return msg
    result = self.summarize([events(1., 'hazardAhead'), events(1.1, 'hazardAhead'), events(2., ), events(3., 'hazardAhead', 'redLightAhead'),
                             events(4., 'speedLimitActive')])
    assert result['alerts'] == {'hazardAhead': 2, 'redLightAhead': 1}

  def test_route_share(self):
    result = self.summarize([message('navInstruction', i, valid=i < 3) for i in range(4)])
    assert result['route'] == 75
    assert self.summarize([])['route'] == 0


class TestNavSummary(OpenpilotTestCase):
  def setup_method(self):
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.root = folder.name
    patcher = patch.object(navsummary.Paths, 'log_root', return_value=self.root)
    patcher.start()
    self.addCleanup(patcher.stop)
    self.parked = True
    self.summaries = NavSummary(lambda: self.parked)

  def write(self, number: int, messages=None, name: str = 'qlog.zst') -> None:
    os.makedirs(os.path.join(self.root, f'{ROUTE}--{number}'), exist_ok=True)
    data = b''.join(m.to_bytes() for m in (minute(number * 60.) if messages is None else messages))
    with open(os.path.join(self.root, f'{ROUTE}--{number}', name), 'wb') as f:
      f.write(zstandard.compress(data))

  def wait(self) -> dict:
    for _ in range(200):
      status, answer = self.summaries.get(ROUTE)
      assert status == 200
      if 'summary' in answer:
        return answer['summary']
      time.sleep(0.05)
    raise AssertionError(answer)

  def test_whole_drive(self):
    for number in range(3):
      self.write(number)
    result = self.wait()
    assert abs(result['km'] - 3.6) <= 0.1 and result['minutes'] == 3 and result['steering'] == 100
    assert self.summaries.get(ROUTE) == (200, {'summary': result})  # kept

  def test_an_unreadable_minute_is_skipped(self):
    self.write(0)
    os.makedirs(os.path.join(self.root, f'{ROUTE}--1'))
    with open(os.path.join(self.root, f'{ROUTE}--1', 'qlog.zst'), 'wb') as f:
      f.write(b'not a recording')
    self.write(2)
    assert self.wait()['minutes'] == 2

  def test_no_such_drive(self):
    assert self.summaries.get(ROUTE) == (404, {'error': NO_DRIVE})

  def test_stops_when_the_car_starts(self):
    self.write(0)
    self.parked = False
    for _ in range(100):
      assert 'summary' not in self.summaries.get(ROUTE)[1]
      time.sleep(0.01)
    self.parked = True
    assert self.wait()['minutes'] == 1

  def test_a_longer_recording_is_summed_again(self):
    self.write(0)
    assert self.wait()['minutes'] == 1
    self.write(1)
    assert self.wait()['minutes'] == 2

  def test_path(self):
    match = PATH.fullmatch(f'/api/drives/{ROUTE}/summary')
    assert match is not None and match[1] == ROUTE
    for bad in (f'/api/drives/{ROUTE}/summary/', '/api/drives/../summary', f'/api/drives/{ROUTE}x/summary'):
      assert PATH.fullmatch(bad) is None
