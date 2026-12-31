"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
from types import SimpleNamespace

import numpy as np

from openpilot.cereal import custom
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.car.cruise import V_CRUISE_UNSET
from openpilot.sunnypilot.selfdrive.controls.lib.roundabout import CAR_HOLD, CAR_LINE, CAR_ROUNDABOUT, GPS_DELAY, INSIDE, \
  M_PER_DEG_LAT, M_PER_DEG_LON, MARGIN, MAX_DECEL, MIN_SPEED, RoundaboutController, Roundabouts, entry_speed

KPH = 1 / 3.6


NOTHING = lambda left: (0, 0.)  # noqa: E731  # what the car reports ahead: kind, distance


class SM(dict):
  logMonoTime: dict[str, int]


class TestRoundabout(OpenpilotTestCase):
  @classmethod
  def setup_class(cls):
    cls.map = Roundabouts()
    # a common one, alone, with a straight 200 m road into it
    for i in range(len(cls.map.lat)):
      if 10. < cls.map.radius[i] < 15. and len(cls.map.near(cls.map.lat[i], cls.map.lon[i], 700.)) == 1:
        for arm in range(cls.map.arms[i], cls.map.arms[i + 1]):
          p = cls.map.xy[cls.map.points[arm]:cls.map.points[arm + 1]] * 0.1
          if len(p) < 4 and np.hypot(*(p[0] - p[-1])) > 195.:
            cls.i, cls.road = i, p
            return
    raise AssertionError("no such roundabout")

  def setup_method(self):
    Params().put_bool("RoundaboutSlowdown", True, block=True)

  def drive(self, v=55 * KPH, off=0., back=False, seconds=40., long=True, gas=lambda left: False, gps_speed=1., follow=True, has_fix=True,
            car=NOTHING):
    """Along the road, through the middle and on: speed, distance to the circle, active, for every frame"""
    self.c = RoundaboutController(SimpleNamespace(openpilotLongitudinalControl=long))
    self.events: list[int] = []
    a, b = (self.road[-1], self.road[0]) if back else (self.road[0], self.road[-1])
    d = (b - a) / np.hypot(*(b - a))
    start = a + d * 25. if back else a - d * 100.  # back: out of the roundabout, on the same road
    total = float(np.hypot(*(b - start)))
    lat0, lon0 = self.map.lat[self.i], self.map.lon[self.i]
    s, accel, out, track, fix, fix_time = 0., 0., [], [], None, 0
    events = SimpleNamespace(add=self.events.append)
    for n in range(int(seconds / DT_MDL)):
      track.append((s, v))
      if n % 20 == 0:
        s0, v0 = track[max(n - round(GPS_DELAY / DT_MDL), 0)]
        x, y = start + d * s0 + np.array([d[1], -d[0]]) * off
        fix = SimpleNamespace(latitude=lat0 + y / M_PER_DEG_LAT, longitude=lon0 + x / (M_PER_DEG_LON * math.cos(math.radians(lat0))),
                              bearingDeg=math.degrees(math.atan2(d[0], d[1])) % 360, speed=v0 * gps_speed, hasFix=has_fix)
        fix_time = n + 1
      kind, distance = car(total - s)
      sm = SM({self.c.gps_service: fix, 'carStateSP': SimpleNamespace(roadControlType=kind, roadControlDistance=distance)})
      sm.logMonoTime = {self.c.gps_service: fix_time}
      left = total - s
      self.c.update(sm, True, gas(left), v, accel, events)
      accel = min(self.c.a_target, 1.) if self.c.active and follow else (1. if follow and v < 55 * KPH else 0.)
      v = max(v + accel * DT_MDL, 0.)
      s += v * DT_MDL
      out.append((v, left, self.c.active, accel))
    return np.array(out)

  def test_slows_to_the_entry_speed_and_lets_go_after(self):
    for v in (30 * KPH, 55 * KPH, 70 * KPH):
      o = self.drive(v)
      entry = entry_speed(self.map.radius[self.i])
      at_line = o[np.argmin(np.abs(o[:, 1] - MARGIN / 2))]
      assert at_line[0] < entry + 3 * KPH, v
      assert o[:, 3].min() >= -MAX_DECEL - 1e-6
      inside = (o[:, 1] < 0) & (o[:, 1] > -self.map.radius[self.i])
      assert o[inside, 0].max() < entry + 3 * KPH
      assert o[o[:, 1] > 0, 0].min() > entry - 2 * KPH  # no crawling
      past = o[:, 1] < -2 * self.map.radius[self.i] - INSIDE - 25.
      assert past.any() and not o[past, 2].any()
    assert self.events == [custom.OnroadEventSP.EventName.roundaboutSlowing]

  def test_only_on_the_road_into_it(self):
    for kwargs in ({"back": True}, {"off": 25.}, {"off": -25.}):
      assert not self.drive(follow=False, seconds=15., **kwargs)[:, 2].any(), kwargs

  def test_a_bad_position_does_nothing(self):
    for kwargs in ({"gps_speed": 0.5}, {"gps_speed": 1.5}, {"has_fix": False}):
      assert not self.drive(follow=False, seconds=15., **kwargs)[:, 2].any(), kwargs

  def test_the_gas_overrides(self):
    o = self.drive(gas=lambda left: left > 60.)
    assert not o[o[:, 1] > 60., 2].any()
    assert o[(o[:, 1] < 50.) & (o[:, 1] > 0.), 2].all()

  def test_off_by_default_and_without_longitudinal_control(self):
    assert not self.drive(long=False, seconds=15.)[:, 2].any()
    assert self.c.v_target == V_CRUISE_UNSET
    Params().remove("RoundaboutSlowdown")
    assert not self.drive(seconds=15.)[:, 2].any()

  @staticmethod
  def reported(left):
    """As the car does it: a roundabout from far away, just a line from 25 m, nothing past it"""
    left -= MARGIN
    return (CAR_ROUNDABOUT, left) if left > 25. else (CAR_LINE, left) if left > 1. else (0, 0.)

  def test_the_car_knows_it_without_gps(self):
    for v in (30 * KPH, 55 * KPH, 70 * KPH):
      o = self.drive(v, has_fix=False, car=self.reported)
      at_line = o[np.argmin(np.abs(o[:, 1] - MARGIN))]
      assert MIN_SPEED - 2 * KPH < at_line[0] < MIN_SPEED + 3 * KPH, v
      assert o[:, 3].min() >= -MAX_DECEL - 1e-6
      past = o[:, 1] < MARGIN - CAR_HOLD - 2.
      assert past.any() and not o[past, 2].any()
      assert self.events == [custom.OnroadEventSP.EventName.roundaboutSlowing]

  def test_the_map_goes_first(self):
    both, alone = self.drive(car=self.reported), self.drive()
    near = alone[:, 1] > 0.
    assert np.abs(both[near, 0].min() - alone[near, 0].min()) < 1.5 * KPH

  def test_other_lines_and_short_reports_do_nothing(self):
    for car in (lambda left: (CAR_LINE, max(left, 0.)), lambda left: (3, max(left, 0.)), lambda left: (CAR_ROUNDABOUT, left) if 100. < left < 104. else (0, 0.),
                lambda left: (CAR_ROUNDABOUT, 60. if left % 6. < 3. else 120.)):
      assert not self.drive(follow=False, seconds=15., has_fix=False, car=car)[:, 2].any()

  def test_a_report_that_goes_away_lets_go(self):
    o = self.drive(has_fix=False, car=lambda left: (CAR_ROUNDABOUT, left - MARGIN) if left > 90. else (0, 0.))
    assert o[o[:, 1] > 100., 2].any() and not o[o[:, 1] < 60., 2].any()

  def test_far_from_israel_nothing_is_near(self):
    assert len(self.map.near(33.82, 35.49, 260.)) == 0  # Beirut's airport, where a spoofed gps often is

  def test_entry_speed_grows_with_the_roundabout(self):
    assert entry_speed(8.) == MIN_SPEED
    assert MIN_SPEED < entry_speed(30.) < entry_speed(50.) <= 11.
