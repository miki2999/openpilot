"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.

Minimal bidirectional text support for short single-line strings (e.g. OSM road names).
raylib draws codepoints strictly left to right, so right-to-left text (Hebrew) must be
reordered into visual order before drawing. This covers the common cases of a short label:
an RTL paragraph with embedded numbers and Latin words. It is not a full UAX #9 implementation.
"""
import unicodedata
from functools import lru_cache

_RTL_CLASSES = ("R", "AL")
_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")
_BRACKETS = {"(": ")", "[": "]", "{": "}"}


def has_rtl(text: str) -> bool:
  return any(unicodedata.bidirectional(ch) in _RTL_CLASSES for ch in text)


def _base_classes(text: str) -> list[str]:
  """R, L, N (neutral) or EN (number), after the weak type rules W4-W7 of UAX #9"""
  raw = [unicodedata.bidirectional(ch) for ch in text]
  classes = ["R" if c in _RTL_CLASSES else "L" if c == "L" else "EN" if c in ("EN", "AN") else "N" for c in raw]

  # one separator between two digits is part of the number: 1.5, 12-14, 10:30
  for i in range(1, len(raw) - 1):
    if raw[i] in ("ES", "CS") and raw[i - 1] == raw[i + 1] == "EN":
      classes[i] = "EN"

  # units touching a number stay with it (80%, 50₪), and so does a leading sign (+10%)
  for i, c in enumerate(raw):
    if c == "EN":
      for step in (-1, 1):
        j = i + step
        while 0 <= j < len(raw) and raw[j] == "ET":
          classes[j] = "EN"
          j += step
  for i in range(len(raw) - 1):
    if raw[i] == "ES" and classes[i] == "N" and classes[i + 1] == "EN" and (i == 0 or text[i - 1] == " "):
      classes[i] = "EN"

  # a number after a Latin word continues it: Highway 6
  strong = "R"
  for i, c in enumerate(classes):
    if c in ("R", "L"):
      strong = c
    elif c == "EN" and strong == "L":
      classes[i] = "L"
  return classes


def _resolve_brackets(text: str, classes: list[str]) -> None:
  """A bracket pair takes one direction, so it is never split: LTR only for LTR content in LTR context (N0)"""
  stack: list[int] = []
  pairs: list[tuple[int, int]] = []
  for i, ch in enumerate(text):
    if ch in _BRACKETS:
      stack.append(i)
    elif stack and ch == _BRACKETS[text[stack[-1]]]:
      pairs.append((stack.pop(), i))
  for start, end in sorted(pairs):
    inside = classes[start + 1:end]
    before = next((c for c in reversed(classes[:start]) if c != "N"), "R")
    ltr = "L" in inside and not ("R" in inside or "EN" in inside) and before == "L"
    classes[start] = classes[end] = "L" if ltr else "R"


@lru_cache(maxsize=64)
def visual_order(text: str) -> str:
  """Return text in left-to-right display order. Text without RTL characters is returned unchanged."""
  if not has_rtl(text):
    return text

  # raylib can't position combining marks (niqqud) and has no glyphs for bidi control characters
  text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Mn", "Cf"))
  text = text.replace("\u2011", "-")  # the font has no non-breaking hyphen
  classes = _base_classes(text)
  _resolve_brackets(text, classes)

  # Neutrals (spaces, punctuation) between two LTR characters belong to that LTR run, all others take the RTL
  # paragraph direction. Numbers count as RTL here, but their digits keep their order.
  resolved = list(classes)
  prev_strong = "R"
  for i, cls in enumerate(classes):
    if cls != "N":
      prev_strong = cls
      continue
    next_strong = next((c for c in classes[i + 1:] if c != "N"), "R")
    resolved[i] = "L" if prev_strong == "L" and next_strong == "L" else "R"

  # Split into directional runs
  runs: list[tuple[str, str]] = []
  for ch, cls in zip(text, resolved, strict=True):
    if runs and runs[-1][0] == cls:
      runs[-1] = (cls, runs[-1][1] + ch)
    else:
      runs.append((cls, ch))

  # RTL paragraph: runs are laid out right to left, RTL runs are reversed (and brackets mirrored),
  # LTR runs (Latin words, numbers) keep their order.
  out = []
  for cls, run in reversed(runs):
    out.append(run[::-1].translate(_MIRROR) if cls == "R" else run)
  return "".join(out)
