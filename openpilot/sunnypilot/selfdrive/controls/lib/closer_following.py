"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.sunnypilot import PARAMS_UPDATE_PERIOD

# Going back to the normal gap when the car ahead brakes hard comes from EVPilot's follow_buffer.py (evpilotgo/openpilot 0b424197)
RESTORE_MIN_SPEED = 11.0  # m/s
RESTORE_LEAD_ACCEL = -2.0  # m/s^2
RESTORE_HOLD_TIME = 3.0  # s
RESTORE_FADE_TIME = 2.0  # s to get closer again, only while driving at speed
SHORT_GAP = (3.0, 0.9)  # m + s, closer than this a car has just cut in, or the one ahead slowed down


def short_gap(v_ego: float, lead) -> bool:
  return bool(lead.present and lead.dRel < SHORT_GAP[0] + SHORT_GAP[1] * v_ego)


class CloserFollowing:
  """How much of the closer gap applies: 1 is all of it, 0 the normal gap"""

  def __init__(self):
    self._params = Params()
    self.frame = -1
    self.enabled = False
    self.hold = 0.0
    self.scale = 1.0

  def update(self, sm: messaging.SubMaster, crash: bool) -> float:
    self.frame += 1
    if self.frame % int(PARAMS_UPDATE_PERIOD / DT_MDL) == 0:
      self.enabled = self._params.get_bool("CloserFollowing")

    v_ego, lead = sm['carState'].vEgo, sm['radarState'].leadOne
    if crash or short_gap(v_ego, lead) or (lead.present and lead.aLeadK < RESTORE_LEAD_ACCEL and v_ego > RESTORE_MIN_SPEED):
      self.hold = RESTORE_HOLD_TIME
      self.scale = 0.0
    elif self.hold > 0.0:
      self.hold -= DT_MDL
    elif v_ego > RESTORE_MIN_SPEED:
      self.scale = min(self.scale + DT_MDL / RESTORE_FADE_TIME, 1.0)
    return self.scale if self.enabled else 0.0
