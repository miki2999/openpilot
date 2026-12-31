"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.cereal import custom

EventNameSP = custom.OnroadEventSP.EventName
EVENTS = {1: EventNameSP.policeAhead, 2: EventNameSP.accidentAhead, 3: EventNameSP.hazardAhead, 4: EventNameSP.roadClosedAhead}  # RoadReportsSP.kind


class RoadReportAlert:
  """Shows what reportsd found ahead. Only a chime and a message."""

  def __init__(self):
    self._count: int | None = None

  def update(self, sm, events_sp) -> None:
    if getattr(sm, "logMonoTime", None) is None or not sm.updated['roadReportsSP']:  # upstream's maneuver tests pass a plain dict
      return
    reports = sm['roadReportsSP']
    if self._count is not None and reports.alertCount > self._count and reports.kind in EVENTS:
      events_sp.add(EVENTS[reports.kind])
    self._count = reports.alertCount
