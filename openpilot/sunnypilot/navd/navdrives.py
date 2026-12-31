"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.


The recorded drives, to download from the phone page to a computer on the same network. Full logs are never uploaded by
themselves, and the ones online are thinned out. Like the updates, this needs a paired browser and a parked car. It only reads,
only the files named here, and never the camera that sees the driver.
"""
import os
import re
import tarfile
import threading
import time
from collections.abc import Callable, Iterator

from openpilot.common.hardware.hw import Paths

FILES = ('qlog.zst', 'rlog.zst', 'qcamera.ts')
ROAD_CAMERAS = ('fcamera.hevc', 'ecamera.hevc')  # large: only with a single minute
SEGMENT = re.compile(r'([0-9a-f]{8}--[0-9a-f]{10})--(\d{1,5})', re.ASCII)
PATH = re.compile(r'/api/drives/([0-9a-f]{8}--[0-9a-f]{10})(?:--(\d{1,5}))?\.tar', re.ASCII)
CHUNK = 1 << 18
MAX_DRIVES = 60
STALLED = 15.  # s without progress until it's cut off
MAX_TIME = 3600.  # s

ONE_AT_A_TIME = 'Another download is running'
NO_DRIVE = 'No such drive'
ERRORS_HE = {
  ONE_AT_A_TIME: 'כבר מתבצעת הורדה. נסה שוב כשהיא תסתיים.',
  NO_DRIVE: 'הנסיעה כבר לא נמצאת במכשיר.',
}


def segments(root: str) -> dict[str, list[int]]:
  """The minutes of each drive that are done recording"""
  drives: dict[str, list[int]] = {}
  try:
    names = os.listdir(root)
  except OSError:
    return {}
  for name in names:
    if (match := SEGMENT.fullmatch(name)) is not None:
      try:
        if any(f.endswith('.lock') for f in os.listdir(os.path.join(root, name))):
          continue
      except OSError:  # not a folder, or deleted since to make room
        continue
      drives.setdefault(match[1], []).append(int(match[2]))
  return {route: sorted(numbers) for route, numbers in drives.items()}


def files(root: str, route: str, numbers: list[int], names: tuple[str, ...]) -> list[tuple[str, os.stat_result]]:
  found = []
  for n in numbers:
    for name in names:
      path = f'{route}--{n}/{name}'
      full = os.path.join(root, path)
      try:
        if os.path.isfile(full) and not os.path.islink(full):
          found.append((path, os.stat(full)))
      except OSError:
        continue
  return found


def padded(size: int) -> int:
  return -(-size // tarfile.BLOCKSIZE) * tarfile.BLOCKSIZE


def tar_size(found: list[tuple[str, os.stat_result]]) -> int:
  return sum(tarfile.BLOCKSIZE + padded(stat.st_size) for _, stat in found) + 2 * tarfile.BLOCKSIZE


def tar_stream(root: str, found: list[tuple[str, os.stat_result]]) -> Iterator[bytes]:
  """The files as a tar of exactly tar_size() bytes. Raises OSError when one of them is gone or got shorter."""
  for path, stat in found:
    info = tarfile.TarInfo(path)
    info.size, info.mtime = stat.st_size, int(stat.st_mtime)
    with open(os.path.join(root, path), 'rb') as f:
      yield info.tobuf(tarfile.USTAR_FORMAT)
      left = stat.st_size
      while left:
        data = f.read(min(CHUNK, left))
        if not data:
          raise OSError(f'{path} got shorter')
        left -= len(data)
        yield data
    yield bytes(padded(stat.st_size) - stat.st_size)
  yield bytes(2 * tarfile.BLOCKSIZE)


class NavDrives:
  def __init__(self, paired: Callable[[str | None], bool], parked: Callable[[], bool]):
    self.paired = paired
    self.parked = parked
    self.lock = threading.Lock()  # held during a download

  def get(self) -> dict:
    root = Paths.log_root()
    drives = []
    for route, numbers in segments(root).items():
      found = files(root, route, numbers, FILES)
      if found:
        drives.append({'route': route, 'minutes': numbers, 'time': int(found[0][1].st_mtime), 'size': tar_size(found)})
    return {'drives': sorted(drives, key=lambda d: d['time'], reverse=True)[:MAX_DRIVES]}

  def find(self, route: str, number: str | None) -> list[tuple[str, os.stat_result]]:
    root = Paths.log_root()
    numbers = segments(root).get(route, [])
    if number is None:
      return files(root, route, numbers, FILES)
    return files(root, route, [n for n in numbers if n == int(number)], FILES + ROAD_CAMERAS)

  def send(self, found: list[tuple[str, os.stat_result]], write: Callable[[bytes], object], keep_open: Callable[[float], None]) -> bool:
    """Returns whether all of it was sent. Ends when the car starts: from then on the device is for driving."""
    start = time.monotonic()
    for i, data in enumerate(tar_stream(Paths.log_root(), found)):
      if i % 16 == 0 and (not self.parked() or time.monotonic() - start > MAX_TIME):
        return False
      keep_open(STALLED)
      write(data)
    return True
