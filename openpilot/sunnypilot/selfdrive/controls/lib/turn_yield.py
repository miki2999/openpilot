"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
from openpilot.common.realtime import DT_CTRL

MAX_SPEED = 9.0  # m/s, only turns at an intersection
MIN_CURVATURE = 0.02  # 1/m, a 50 m radius: less isn't a turn
INWARD_TORQUE = 1.0  # Nm into the turn. steeringPressed stays on for a moment after the driver lets go, when the torque swings back
RETURN_RATE = 0.015  # 1/m/s the turn may tighten again once the driver lets go


class TurnYield:
  """In a slow, tight turn the model sometimes asks for much more steering than the road has, and pulls toward the inner
  curb. The driver holding the wheel back then only holds it for as long as they push. With this the requested turn drops
  to the one the driver holds, and tightens again only slowly, so the steering stays on without pulling back.
  It never asks for more steering than the model, and steering into the turn gives all of it back at once."""

  def __init__(self):
    self.enabled = False
    self.cap: float | None = None

  def update(self, lat_active: bool, v_ego: float, driver_torque: float, driver_pressed: bool, wanted: float, actual: float) -> float:
    """Curvatures are positive to the right, driver_torque is positive to the left. Returns the curvature to steer"""
    side = 1.0 if wanted > 0 else -1.0
    if not self.enabled or not lat_active or (self.cap is not None and self.cap * side < 0):
      self.cap = None
    if not self.enabled or not lat_active:
      return wanted

    outward, held = driver_torque * side > 0, max(actual * side, 0.0)
    if driver_pressed and driver_torque * side < -INWARD_TORQUE:
      self.cap = None
    elif driver_pressed and outward and v_ego < MAX_SPEED and abs(wanted) > MIN_CURVATURE and held < abs(wanted):
      # 1e-6 keeps the side when the driver holds the wheel straight
      self.cap = side * max(min(held, abs(self.cap) if self.cap is not None else held), 1e-6)
    elif self.cap is not None:
      self.cap += side * RETURN_RATE * DT_CTRL

    if self.cap is not None and abs(wanted) <= abs(self.cap):
      self.cap = None
    return wanted if self.cap is None else self.cap
