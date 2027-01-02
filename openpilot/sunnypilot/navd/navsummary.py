"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.


A drive in a few numbers, for the phone page: how far, how much of it the system drove, how often the driver stepped in,
and which alerts came up. Worked out from the drive's own recording, on the device, while the car is parked: nothing runs
for it during a drive, and nothing leaves the device. No positions are read.
"""
import os
import re
import threading
from collections.abc import Callable, Iterator

import zstandard

from openpilot.cereal import log
from openpilot.common.hardware.hw import Paths
from openpilot.sunnypilot.navd.navdrives import segments

MOVING = 0.5  # m/s
MAX_STEP = 1.0  # s between two car messages that still counts as driving: the recording may have a hole
HARD_BRAKE = -2.5  # m/s^2 the system asked for
EPISODE = 3.0  # s between two of the same kind
STEERING_LOST_SPEED = 5.0  # m/s: slower, the steering going off is a stop or a parking
ALERTS = ('redLightAhead', 'stopLineAhead', 'speedCameraAhead', 'policeAhead', 'accidentAhead', 'hazardAhead', 'roadClosedAhead')
MAX_KEPT = 30  # summaries

NO_DRIVE = 'No such drive'
PATH = re.compile(r'/api/drives/([0-9a-f]{8}--[0-9a-f]{10})/summary', re.ASCII)


def messages(path: str) -> Iterator:
  with open(path, 'rb') as f:
    data = zstandard.ZstdDecompressor().stream_reader(f).read()
  yield from log.Event.read_multiple_bytes(data)


class Summary:
  """Fed a drive's messages in order."""

  def __init__(self):
    self.meters = self.moving = self.steering = self.speed = 0.
    self.counts = dict.fromkeys(('brake', 'gas', 'steeringLost', 'hardBrake'), 0)
    self.alerts: dict[str, int] = {}
    self.route_messages = self.route_valid = 0
    self.version = ''
    self._last: float | None = None
    self._lat = self._long = False
    self._brake = self._gas = False
    self._hard_brake_time = -EPISODE
    self._events: set[str] = set()
    self._v_ego = 0.

  def add(self, message) -> None:
    which, now = message.which(), message.logMonoTime * 1e-9
    if which == 'carState':
      CS = message.carState
      step = now - self._last if self._last is not None else 0.
      self._last = now
      if 0. < step <= MAX_STEP and CS.vEgo > MOVING:
        self.meters += CS.vEgo * step
        self.moving += step
        self.steering += step * self._lat
        self.speed += step * self._long
      # only a press that starts while the system holds the speed
      self.counts['brake'] += CS.brakePressed and not self._brake and self._long and CS.vEgo > MOVING
      self.counts['gas'] += CS.gasPressed and not self._gas and self._long and CS.vEgo > MOVING
      self._brake, self._gas, self._v_ego = CS.brakePressed, CS.gasPressed, CS.vEgo
    elif which == 'carControl':
      CC = message.carControl
      self.counts['steeringLost'] += self._lat and not CC.latActive and self._v_ego > STEERING_LOST_SPEED
      if CC.longActive and CC.actuators.accel < HARD_BRAKE and not self._brake:
        self.counts['hardBrake'] += now - self._hard_brake_time > EPISODE
        self._hard_brake_time = now
      self._lat, self._long = CC.latActive, CC.longActive
    elif which == 'onroadEventsSP':
      names = {str(event.name) for event in message.onroadEventsSP.events}
      for name in names - self._events:
        if name in ALERTS:
          self.alerts[name] = self.alerts.get(name, 0) + 1
      self._events = names
    elif which == 'navInstruction':
      self.route_messages += 1
      self.route_valid += message.valid
    elif which == 'initData':
      self.version = message.initData.gitCommit[:7]

  def result(self) -> dict:
    share = lambda part: round(100 * part / self.moving) if self.moving else 0  # noqa: E731
    return {'km': round(self.meters / 1000, 1), 'minutes': round(self.moving / 60), 'steering': share(self.steering),
            'speed': share(self.speed), 'route': round(100 * self.route_valid / self.route_messages) if self.route_messages else 0,
            'version': self.version, 'alerts': self.alerts, **{key: int(count) for key, count in self.counts.items()}}


class NavSummary:
  """One drive at a time, in its own thread, and only while the car is parked. The page asks again until it's done."""

  def __init__(self, parked: Callable[[], bool]):
    self.parked = parked
    self.lock = threading.Lock()
    self.done: dict[tuple[str, int], dict] = {}  # (route, minutes recorded): a drive that's still being recorded changes
    self.running: tuple[str, int] | None = None
    self.progress = 0

  def get(self, route: str) -> tuple[int, dict]:
    root = Paths.log_root()
    numbers = segments(root).get(route, [])
    if not numbers:
      return 404, {'error': NO_DRIVE}
    key = (route, len(numbers))
    with self.lock:
      if key in self.done:
        return 200, {'summary': self.done[key]}
      if self.running is None:
        self.running, self.progress = key, 0
        threading.Thread(target=self.work, args=(root, key, numbers), daemon=True).start()
      if self.running == key:
        return 200, {'progress': self.progress, 'of': len(numbers)}
      return 200, {'busy': True}

  def work(self, root: str, key: tuple[str, int], numbers: list[int]) -> None:
    summary, complete = Summary(), True
    try:
      for number in numbers:
        if not self.parked():  # the device is for driving now
          complete = False
          break
        try:
          for message in messages(os.path.join(root, f'{key[0]}--{number}', 'qlog.zst')):
            summary.add(message)
        except Exception:  # a minute that's gone, cut short or unreadable: the rest still counts
          pass
        with self.lock:
          self.progress += 1
    finally:
      with self.lock:
        if complete:
          while len(self.done) >= MAX_KEPT:
            self.done.pop(next(iter(self.done)))
          self.done[key] = summary.result()
        self.running = None
