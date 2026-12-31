"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import math
import tempfile
from pathlib import Path
from types import SimpleNamespace

from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.selfdrive.controls.lib.roundabout import M_PER_DEG_LAT, M_PER_DEG_LON
from openpilot.sunnypilot.selfdrive.controls.lib.speed_camera_alert import SpeedCameraAlert

LAT, LON = 31.0, 34.5  # an empty place


class SM(dict):
  logMonoTime: dict


class TestSpeedCameraAlert(OpenpilotTestCase):
  def setup_method(self):
    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.dir = Path(tmp.name)

  def drive(self, kph=100., limit=90, heading=0, side=8., car_limit=0., on=True, has_fix=True, gps_error=0., slow_to=None):
    """North past a camera, 800 m before it to 200 m after. Returns the distances of the alerts."""
    path = self.dir / "cameras.csv"
    path.write_text(f"# credit\n{LAT},{LON},{heading},{limit}\n")
    Params().put_bool("SpeedCameraAlert", on, block=True)
    alert, events, v, y, alerts = SpeedCameraAlert(str(path)), [], kph * CV.KPH_TO_MS, -800., []
    for i in range(1000):
      if slow_to is not None and y > -500.:
        v = slow_to * CV.KPH_TO_MS
      sm = SM({alert._gps_service: SimpleNamespace(hasFix=has_fix, latitude=LAT + y / M_PER_DEG_LAT, speed=v + gps_error, bearingDeg=0.,
                                                   longitude=LON - side / (M_PER_DEG_LON * math.cos(math.radians(LAT)))),
               'carState': SimpleNamespace(vEgo=v), 'carStateSP': SimpleNamespace(speedLimit=car_limit * CV.KPH_TO_MS)})
      sm.logMonoTime = {alert._gps_service: i + 1}
      alert.update(sm, SimpleNamespace(add=events.append))
      alerts += [-y] * (len(events) - len(alerts))
      y += v * 0.2
      if y > 200.:
        break
    return alerts

  def test_warns_once_in_time(self):
    alerts = self.drive()
    assert len(alerts) == 1 and 240. < alerts[0] < 310.

  def test_quiet_within_the_limit(self):
    assert self.drive(kph=91.) == []
    assert self.drive(slow_to=88.) == []

  def test_the_car_knows_a_lower_limit(self):
    assert len(self.drive(kph=85., car_limit=70.)) == 1
    assert self.drive(kph=85., car_limit=100.) == []

  def test_other_direction_and_other_road(self):
    assert self.drive(heading=180) == []
    assert self.drive(heading=90) == []
    assert self.drive(side=80.) == []

  def test_off_bad_gps_or_no_list(self):
    assert self.drive(on=False) == []
    assert self.drive(has_fix=False) == []
    assert self.drive(gps_error=8.) == []
    Params().put_bool("SpeedCameraAlert", True, block=True)
    alert = SpeedCameraAlert(str(self.dir / "none.csv"))
    alert.update(SM(), SimpleNamespace(add=None))
    assert not alert._load()

  def test_the_real_list(self):
    alert = SpeedCameraAlert()
    assert alert._load() and len(alert._cameras) > 100
