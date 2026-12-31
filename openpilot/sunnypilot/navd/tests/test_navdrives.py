"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

"""
import http.client
import io
import json
import os
import tarfile
import tempfile
import threading
import time
from unittest.mock import patch

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.navd import navdrives, navweb
from openpilot.sunnypilot.navd.navdrives import NO_DRIVE, ONE_AT_A_TIME
from openpilot.sunnypilot.navd.navupdate import NOT_PAIRED, NOT_PARKED, page_code
from openpilot.sunnypilot.navd.navweb import NavWeb, Server, make_handler

ROUTE = '0000000b--5b91fe1788'
SECRET = b'the driver'


class TestNavDrives(OpenpilotTestCase):
  def setup_method(self):
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.root = os.path.join(folder.name, 'realdata')
    self.content = {}
    for n in (0, 1, 2, 10):
      for name, size in (('qlog.zst', 0), ('rlog.zst', 700_001), ('qcamera.ts', 512), ('fcamera.hevc', 900_000)):
        self.write(f'{ROUTE}--{n}/{name}', os.urandom(size))
      self.write(f'{ROUTE}--{n}/dcamera.hevc', SECRET, keep=False)
    self.write(f'{ROUTE}--11/rlog.zst', b'recording now', keep=False)
    self.write(f'{ROUTE}--11/rlog.lock', b'', keep=False)
    self.write('boot/0.zst', SECRET, keep=False)
    self.write('../secret', SECRET, keep=False)
    env = patch.dict(os.environ, {'LOG_ROOT': self.root})
    env.start()
    self.addCleanup(env.stop)
    self.params = Params()
    self.params.put_bool("IsOffroad", True, block=True)
    self.navweb = NavWeb(self.params)
    self.server = Server(('127.0.0.1', 0), make_handler(self.navweb))
    threading.Thread(target=self.server.serve_forever, daemon=True).start()
    self.addCleanup(self.server.server_close)
    self.addCleanup(self.server.shutdown)
    self.cookie = None

  def write(self, path, data, keep=True):
    full = os.path.join(self.root, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, 'wb') as f:
      f.write(data)
    if keep:
      self.content[path] = data

  def request(self, method, path, body=None, headers=None):
    connection = http.client.HTTPConnection('127.0.0.1', self.server.server_address[1], timeout=10)
    try:
      cookie = {'Cookie': self.cookie} if self.cookie else {}
      connection.request(method, path, body, {'Content-Type': 'application/json', **cookie, **(headers or {})})
      response = connection.getresponse()
      return response.status, response.read(), response
    finally:
      connection.close()

  def pair(self):
    _, _, response = self.request('POST', '/api/pair', json.dumps({'code': page_code(self.params)}))
    self.cookie = response.getheader('Set-Cookie').split(';')[0]

  def refused(self, path, status, error):
    got = self.request('GET', path)
    assert (got[0], json.loads(got[1])) == (status, {'error': error}), path

  def unpacked(self, data):
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
      return {member.name: tar.extractfile(member).read() for member in tar.getmembers()}

  def test_needs_pairing_and_a_parked_car(self):
    paths = ('/api/drives', f'/api/drives/{ROUTE}.tar', f'/api/drives/{ROUTE}--0.tar')
    for path in paths:
      self.refused(path, 401, NOT_PAIRED)
    self.pair()
    for parked in (False, None):
      if parked is None:
        self.params.remove("IsOffroad")
      else:
        self.params.put_bool("IsOffroad", parked, block=True)
      for path in paths:
        self.refused(path, 409, NOT_PARKED)

  def test_whole_drive(self):
    self.pair()
    drives = json.loads(self.request('GET', '/api/drives')[1])['drives']
    assert [(d['route'], d['minutes']) for d in drives] == [(ROUTE, [0, 1, 2, 10])]
    status, data, response = self.request('GET', f'/api/drives/{ROUTE}.tar')
    assert status == 200 and len(data) == drives[0]['size'] == int(response.getheader('Content-Length'))
    assert self.unpacked(data) == {path: d for path, d in self.content.items() if 'fcamera' not in path}
    assert SECRET not in data

  def test_one_minute_has_the_road_camera(self):
    self.pair()
    status, data, _ = self.request('GET', f'/api/drives/{ROUTE}--1.tar')
    assert status == 200 and SECRET not in data
    assert self.unpacked(data) == {path: d for path, d in self.content.items() if path.startswith(f'{ROUTE}--1/')}

  def test_only_drives(self):
    self.pair()
    for path in (f'/api/drives/{ROUTE}--11.tar', f'/api/drives/{ROUTE}--5.tar', '/api/drives/0000000c--5b91fe1788.tar'):
      self.refused(path, 404, NO_DRIVE)
    for path in ('/api/drives/', '/api/drives/boot.tar', '/api/drives/../secret', '/api/drives/..%2fsecret', '/api/drives/../../secret.tar',
                 f'/api/drives/{ROUTE}--1/dcamera.hevc', f'/api/drives/{ROUTE}--1.tar/..', f'/api/drives/{ROUTE}.tar?x', f'/api/drives/{ROUTE}--%D9%A1.tar'):
      status, data, _ = self.request('GET', path)
      assert status == 404 and SECRET not in data, path

  def test_links_are_not_followed(self):
    os.symlink(os.path.join(self.root, '../secret'), os.path.join(self.root, f'{ROUTE}--3-link'))
    os.makedirs(os.path.join(self.root, f'{ROUTE}--4'))
    os.symlink(os.path.join(self.root, '../secret'), os.path.join(self.root, f'{ROUTE}--4/rlog.zst'))
    self.pair()
    assert SECRET not in self.request('GET', f'/api/drives/{ROUTE}.tar')[1]
    self.refused(f'/api/drives/{ROUTE}--4.tar', 404, NO_DRIVE)

  def test_other_sites(self):
    self.pair()
    assert self.request('GET', f'/api/drives/{ROUTE}.tar', headers={'Host': 'evil.example'})[0] == 421
    assert self.request('GET', f'/api/drives/{ROUTE}.tar', headers={'Origin': 'http://evil.example'})[0] == 403
    assert self.request('POST', '/api/drives', '{}')[0] == 404

  def test_one_at_a_time_and_free_again(self):
    self.pair()
    with self.navweb.drives.lock:
      self.refused(f'/api/drives/{ROUTE}.tar', 409, ONE_AT_A_TIME)
    for _ in range(3):
      assert self.request('GET', f'/api/drives/{ROUTE}.tar')[0] == 200
    self.refused('/api/drives/0000000c--5b91fe1788.tar', 404, NO_DRIVE)
    assert not self.navweb.drives.lock.locked()

  def cut_off(self):
    try:
      self.request('GET', f'/api/drives/{ROUTE}.tar')
    except http.client.IncompleteRead:
      return True
    return False

  def test_stops_when_the_car_starts(self):
    self.pair()
    parked = iter([True, True])  # the request, the first chunk
    self.navweb.drives.parked = lambda: next(parked, False)
    with patch.object(navdrives, 'CHUNK', 4096):
      assert self.cut_off()
    assert not self.navweb.drives.lock.locked()

  def test_a_file_that_shrinks_never_looks_complete(self):
    self.pair()
    find = self.navweb.drives.find

    def deleted_after(*args):
      found = find(*args)
      os.truncate(os.path.join(self.root, f'{ROUTE}--2/rlog.zst'), 10)
      return found
    self.navweb.drives.find = deleted_after
    assert self.cut_off()

  def test_a_long_download_is_not_cut_off_and_a_stalled_one_is(self):
    self.pair()
    with patch.object(navweb, 'MAX_CONNECTION_TIME', 1.), patch.object(navdrives, 'STALLED', 1.), patch.object(navdrives, 'CHUNK', 100_000):
      stream = navdrives.tar_stream

      def slow(*args):
        for data in stream(*args):
          time.sleep(.05)
          yield data
      with patch.object(navdrives, 'tar_stream', slow):
        start = time.monotonic()
        status, data, _ = self.request('GET', f'/api/drives/{ROUTE}.tar')
        assert status == 200 and time.monotonic() - start > 2. and len(self.unpacked(data)) == 12

      def stuck(*args):
        yield b'x'
        time.sleep(2.5)
        yield b'x' * 10_000_000
      with patch.object(navdrives, 'tar_stream', stuck):
        assert self.cut_off()
