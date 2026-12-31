"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Software updates from the phone page. The page itself has no password: this part needs a browser that was paired once with the
code on the comma's screen, and a parked car. It runs what the buttons in Settings, Software do, and nothing else: it can't
change the branch or where updates come from.
"""
import hmac
import http.cookies
import secrets
import subprocess
import threading
import time

from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog

COOKIE = 'comma_page'
COOKIE_AGE = 365 * 24 * 3600  # s
CODE_LENGTH = 6
MAX_WRONG_CODES = 5
LOCK_TIME = 600.  # s

WRONG_CODE = 'Wrong code'
LOCKED = 'Too many wrong codes'
NOT_PAIRED = 'Pair this browser first'
NOT_PARKED = 'Only while the car is parked'
NO_UPDATE = 'No update is ready to install'
BUSY = 'The updater is busy'
ERRORS_HE = {
  WRONG_CODE: 'הקוד שגוי. הוא מופיע במכשיר: Settings, Navigation.',
  LOCKED: 'יותר מדי קודים שגויים. נסה שוב בעוד 10 דקות.',
  NOT_PAIRED: 'הדפדפן הזה עוד לא מחובר. הזן את הקוד מהמכשיר.',
  NOT_PARKED: 'אפשר רק כשהרכב כבוי.',
  NO_UPDATE: 'אין עדכון מוכן להתקנה.',
  BUSY: 'המכשיר כבר בודק או מוריד עדכון.',
}


def page_code(params: Params) -> str:
  """The code to pair a browser with, made the first time it's needed"""
  code = params.get("PhonePageCode")
  if not code:
    code = ''.join(secrets.choice('0123456789') for _ in range(CODE_LENGTH))
    params.put("PhonePageCode", code, block=True)
  return code


def new_page_code(params: Params) -> None:
  """A new code, which also signs out every browser paired before"""
  params.remove("PhonePageKey")
  params.remove("PhonePageCode")
  page_code(params)


def signal_updater(name: str) -> None:
  subprocess.run(['pkill', f'-{name}', '-f', 'openpilot.system.updated.updated'], check=False)


class NavUpdate:
  def __init__(self, params: Params):
    self.params = params
    self.lock = threading.Lock()
    self.wrong_codes = 0
    self.locked_until = 0.
    self.routes = {'/api/update/check': self.check, '/api/update/download': self.download, '/api/update/install': self.install}

  def _key(self) -> str:
    key = self.params.get("PhonePageKey")
    if not key:
      key = secrets.token_hex(32)
      self.params.put("PhonePageKey", key, block=True)
    return key

  def paired(self, cookies: str | None) -> bool:
    try:
      cookie = http.cookies.SimpleCookie(cookies or '').get(COOKIE)
    except http.cookies.CookieError:
      return False
    key = self.params.get("PhonePageKey")  # none before the first pairing: nothing matches it
    return bool(cookie is not None and key) and hmac.compare_digest(cookie.value.encode(), key.encode())

  def pair(self, body: dict) -> tuple[int, dict, dict]:
    code = str(body.get('code', '')).strip()
    with self.lock:  # one at a time, so that many requests at once get no more tries
      if time.monotonic() < self.locked_until:
        return 429, {'error': LOCKED}, {}
      if not hmac.compare_digest(code.encode(), page_code(self.params).encode()):
        self.wrong_codes += 1
        if self.wrong_codes >= MAX_WRONG_CODES:
          self.wrong_codes = 0
          self.locked_until = time.monotonic() + LOCK_TIME
          cloudlog.warning("navupdate: locked after wrong codes")
        return 403, {'error': WRONG_CODE}, {}
      self.wrong_codes = 0
      cookie = f'{COOKIE}={self._key()}; Max-Age={COOKIE_AGE}; Path=/; HttpOnly; SameSite=Strict'
      return 200, self.state(), {'Set-Cookie': cookie}

  def parked(self) -> bool:
    return self.params.get("IsOffroad") is True  # unknown isn't parked

  def ready(self) -> bool:
    # after a check, the updater also calls an older download ready, even the version that's running
    return bool(self.params.get("UpdateAvailable")) and not self.params.get("UpdaterFetchAvailable")

  def state(self) -> dict:
    get = self.params.get
    return {'paired': True, 'parked': self.parked(), 'updater': get("UpdaterState") or 'idle', 'version': get("UpdaterCurrentDescription") or '',
            'commit': (get("GitCommit") or '')[:7], 'branch': get("GitBranch") or '', 'newer': bool(get("UpdaterFetchAvailable")),
            'ready': self.ready(), 'readyVersion': get("UpdaterNewDescription") or '', 'failed': bool(get("UpdateFailedCount"))}

  def _signal(self, name: str) -> tuple[int, dict]:
    if (self.params.get("UpdaterState") or 'idle') != 'idle':
      return 409, {'error': BUSY}
    signal_updater(name)
    return 200, self.state()

  def check(self) -> tuple[int, dict]:
    return self._signal('SIGUSR1')

  def download(self) -> tuple[int, dict]:
    return self._signal('SIGHUP')

  def install(self) -> tuple[int, dict]:
    if not self.ready():
      return 409, {'error': NO_UPDATE}
    cloudlog.warning("navupdate: rebooting to install the update")
    self.params.put_bool("DoReboot", True, block=True)
    return 200, self.state()

  def get(self, cookies: str | None) -> tuple[int, dict]:
    return 200, self.state() if self.paired(cookies) else {'paired': False}

  def post(self, path: str, cookies: str | None) -> tuple[int, dict]:
    if not self.paired(cookies):
      return 401, {'error': NOT_PAIRED}
    if not self.parked():
      return 409, {'error': NOT_PARKED}
    return self.routes[path]()
