"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

The address the reports of other drivers come from, set on the phone page. The area the car drives in is sent there, so it needs
a browser paired with the code on the comma's screen.
"""
from urllib.parse import urlsplit

from openpilot.common.params import Params
from openpilot.sunnypilot.navd.navupdate import NOT_PAIRED
from openpilot.sunnypilot.navd.reportsd import valid_address

BAD_ADDRESS = 'Not a valid https address'
ERRORS_HE = {BAD_ADDRESS: 'הכתובת לא תקינה. היא צריכה להתחיל ב-https, בלי סימן שאלה.'}


class NavReports:
  PATH = '/api/reports'

  def __init__(self, params: Params, paired):
    self.params = params
    self.paired = paired
    self.live: dict | None = None  # what reportsd says, while driving

  def update(self, sm) -> None:
    running = sm.alive.get('roadReportsSP') and sm.valid.get('roadReportsSP')
    self.live = {'connected': sm['roadReportsSP'].connected, 'reports': sm['roadReportsSP'].reports} if running else None

  def state(self) -> dict:
    address = self.params.get("RoadReportsAddress") or ''
    return {'paired': True, 'enabled': self.params.get_bool("RoadReports"), 'host': (urlsplit(address).hostname or '') if valid_address(address) else '',
            'live': self.live}

  def get(self, cookies: str | None) -> tuple[int, dict]:
    return 200, self.state() if self.paired(cookies) else {'paired': False}

  def post(self, body: dict, cookies: str | None) -> tuple[int, dict]:
    if not self.paired(cookies):
      return 401, {'error': NOT_PAIRED}
    address = body.get('address')
    if not isinstance(address, str) or (address.strip() and not valid_address(address.strip())):
      return 400, {'error': BAD_ADDRESS}
    if address.strip():
      self.params.put("RoadReportsAddress", address.strip(), block=True)
    else:
      self.params.remove("RoadReportsAddress")
    return 200, self.state()
