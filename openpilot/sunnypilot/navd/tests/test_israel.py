"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from datetime import UTC, datetime

from openpilot.common.parameterized import parameterized
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.navd.israel import in_israel, israel_time


class TestIsrael(OpenpilotTestCase):
  @parameterized.expand([
    ((2026, 1, 15, 12, 0), "14:00"),
    ((2026, 7, 15, 12, 0), "15:00"),
    ((2026, 3, 26, 23, 59), "01:59"),  # Friday 27 March, before 2:00
    ((2026, 3, 27, 0, 0), "03:00"),
    ((2026, 10, 24, 22, 59), "01:59"),  # Sunday 25 October, before 2:00
    ((2026, 10, 24, 23, 0), "01:00"),
    ((2024, 3, 29, 0, 0), "03:00"),  # the last Sunday is 31 March
    ((2027, 10, 30, 23, 0), "01:00"),  # and 31 October
  ])
  def test_time(self, utc, expected):
    assert f"{israel_time(datetime(*utc, tzinfo=UTC).timestamp()):%H:%M}" == expected

  @parameterized.expand([(32.08, 34.78, True), (29.55, 34.95, True), (33.2, 35.57, True), (37.77, -122.42, False), (0., 0., False)])
  def test_place(self, latitude, longitude, expected):
    assert in_israel(latitude, longitude) == expected
