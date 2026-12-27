"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import calendar
from datetime import UTC, datetime, timedelta

LATITUDES = (29.3, 33.5)
LONGITUDES = (34.1, 35.95)


def in_israel(latitude: float, longitude: float) -> bool:
  """Roughly: a box, which also takes in some of the land around it."""
  return LATITUDES[0] <= latitude <= LATITUDES[1] and LONGITUDES[0] <= longitude <= LONGITUDES[1]


def _last_sunday(year: int, month: int) -> datetime:
  day = datetime(year, month, calendar.monthrange(year, month)[1], tzinfo=UTC)
  return day - timedelta(days=(day.weekday() + 1) % 7)


def israel_time(timestamp: float) -> datetime:
  """The local time in Israel, with its daylight saving rule: from the Friday before the last Sunday of March at 2:00 to the
  last Sunday of October at 2:00. The comma's own clock runs on UTC."""
  now = datetime.fromtimestamp(timestamp, UTC)
  start = _last_sunday(now.year, 3) - timedelta(days=2)  # 2:00 at UTC+2
  end = _last_sunday(now.year, 10) - timedelta(hours=1)  # 2:00 at UTC+3
  return now + timedelta(hours=3 if start <= now < end else 2)
