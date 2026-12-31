"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import http.client
import json
import threading
from unittest.mock import patch

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.sunnypilot.navd import navupdate
from openpilot.sunnypilot.navd.navupdate import ERRORS_HE, LOCK_TIME, LOCKED, MAX_WRONG_CODES, NO_UPDATE, NOT_PAIRED, NOT_PARKED, WRONG_CODE, \
  new_page_code, page_code
from openpilot.sunnypilot.navd.navweb import PAGE, NavWeb, Server, make_handler

ACTIONS = ('check', 'download', 'install')


class TestNavUpdate(OpenpilotTestCase):
  def setup_method(self):
    self.params = Params()
    self.params.put_bool("IsOffroad", True, block=True)
    self.signals: list[str] = []
    patcher = patch.object(navupdate, 'signal_updater', self.signals.append)
    patcher.start()
    self.addCleanup(patcher.stop)
    self.server = Server(('127.0.0.1', 0), make_handler(NavWeb(self.params)))
    threading.Thread(target=self.server.serve_forever, daemon=True).start()
    self.addCleanup(self.server.server_close)
    self.addCleanup(self.server.shutdown)
    self.cookie: str | None = None

  def request(self, method, path, body=None, headers=None):
    connection = http.client.HTTPConnection('127.0.0.1', self.server.server_address[1], timeout=5)
    try:
      cookie = {'Cookie': self.cookie} if self.cookie else {}
      connection.request(method, path, None if body is None else json.dumps(body), {'Content-Type': 'application/json', **cookie, **(headers or {})})
      response = connection.getresponse()
      return response.status, json.loads(response.read()), response.getheader('Set-Cookie')
    finally:
      connection.close()

  def pair(self, code=None):
    status, payload, cookie = self.request('POST', '/api/pair', {'code': page_code(self.params) if code is None else code})
    if cookie:
      self.cookie = cookie.split(';')[0]
    return status, payload, cookie

  def acts(self):
    return bool(self.signals) or self.params.get_bool("DoReboot")

  def test_nothing_without_pairing(self):
    self.params.put_bool("UpdateAvailable", True, block=True)
    assert self.request('GET', '/api/update')[1] == {'paired': False}
    for cookie in (None, 'comma_page=', 'comma_page=' + 'a' * 64, 'comma_page=None', f'comma_page={page_code(self.params)}', '\x01;;='):
      self.cookie = cookie
      for action in ACTIONS:
        status, payload, _ = self.request('POST', f'/api/update/{action}', {})
        assert (status, payload) == (401, {'error': NOT_PAIRED}), (cookie, action)
    assert not self.acts()

  def test_pairs_once_and_stays(self):
    status, payload, cookie = self.pair()
    assert status == 200 and payload['paired'] and 'HttpOnly' in cookie and 'SameSite=Strict' in cookie
    assert page_code(self.params) not in cookie and page_code(self.params) not in json.dumps(payload)
    assert self.request('GET', '/api/update')[1]['paired']

  def test_guessing_locks(self):
    code = page_code(self.params)
    wrong = '000000' if code != '000000' else '111111'
    for _ in range(MAX_WRONG_CODES):
      assert self.pair(wrong)[:2] == (403, {'error': WRONG_CODE})
    assert self.pair()[:2] == (429, {'error': LOCKED})  # the right one too
    with patch.object(navupdate.time, 'monotonic', return_value=navupdate.time.monotonic() + LOCK_TIME + 1):
      assert self.pair()[0] == 200

  def test_many_guesses_at_once_get_no_more_tries(self):
    page_code(self.params)
    results = []
    threads = [threading.Thread(target=lambda: results.append(self.request('POST', '/api/pair', {'code': 'x'})[0])) for _ in range(12)]
    for t in threads:
      t.start()
    for t in threads:
      t.join()
    assert results.count(403) == MAX_WRONG_CODES and results.count(429) == 12 - MAX_WRONG_CODES

  def test_odd_codes(self):
    for code in ('', None, [], {'a': 1}):
      assert self.request('POST', '/api/pair', {'code': code})[0] in (403, 429)

  def test_a_new_code_signs_everyone_out(self):
    self.pair()
    old = page_code(self.params)
    new_page_code(self.params)
    assert self.request('POST', '/api/update/check', {})[0] == 401
    assert page_code(self.params) != old or self.pair(old)[0] == 200

  def test_only_while_parked(self):
    self.pair()
    self.params.put_bool("UpdateAvailable", True, block=True)
    for offroad in (False, None):
      if offroad is None:
        self.params.remove("IsOffroad")
      else:
        self.params.put_bool("IsOffroad", offroad, block=True)
      for action in ACTIONS:
        assert self.request('POST', f'/api/update/{action}', {})[:2] == (409, {'error': NOT_PARKED})
    assert not self.acts()

  def test_the_three_steps(self):
    self.pair()
    assert self.request('POST', '/api/update/install', {})[1] == {'error': NO_UPDATE} and not self.acts()
    assert self.request('POST', '/api/update/check', {})[0] == 200
    assert self.request('POST', '/api/update/download', {})[0] == 200
    assert self.signals == ['SIGUSR1', 'SIGHUP']  # as Settings, Software does
    self.params.put("UpdaterState", "downloading...", block=True)
    assert self.request('POST', '/api/update/check', {})[0] == 409 and len(self.signals) == 2
    self.params.put_bool("UpdateAvailable", True, block=True)
    assert self.request('POST', '/api/update/install', {})[0] == 200 and self.params.get_bool("DoReboot")

  def test_an_old_download_is_not_ready(self):
    # 31.12: after a check found a new version, the page offered to install the one that was running
    self.pair()
    self.params.put_bool("UpdateAvailable", True, block=True)
    self.params.put_bool("UpdaterFetchAvailable", True, block=True)
    state = self.request('GET', '/api/update')[1]
    assert state['newer'] and not state['ready']
    assert self.request('POST', '/api/update/install', {})[1] == {'error': NO_UPDATE} and not self.acts()
    self.params.put_bool("UpdaterFetchAvailable", False, block=True)  # downloaded
    assert self.request('GET', '/api/update')[1]['ready']

  def test_no_other_site_and_no_get(self):
    self.pair()
    self.params.put_bool("UpdateAvailable", True, block=True)
    assert self.request('POST', '/api/update/install', {}, {'Origin': 'http://evil.example'})[0] == 403
    assert self.request('POST', '/api/update/install', {}, {'Host': 'evil.example'})[0] == 421
    assert self.request('POST', '/api/update/install', {}, {'Content-Type': 'text/plain'})[0] == 415
    assert self.request('GET', '/api/update/install')[0] == 404
    assert self.request('POST', '/api/update/uninstall', {})[0] == 404
    assert not self.acts()

  def test_the_page_never_has_the_code(self):
    code = page_code(self.params)
    self.pair()
    for path in ('/api/state', '/api/update'):
      assert code not in json.dumps(self.request('GET', path)[1])
    assert ERRORS_HE[WRONG_CODE].split('.')[0] in PAGE
