import pytest

from openpilot.system.ui.sunnypilot.lib.bidi import has_rtl, visual_order


@pytest.mark.parametrize("text", ["", "Main Street", "I-95 N", "Route 66 (Old)", "Rue de l'Église"])
def test_ltr_unchanged(text):
  assert not has_rtl(text)
  assert visual_order(text) == text


@pytest.mark.parametrize("logical, visual", [
  ("הרצל", "לצרה"),
  ("דרך בגין", "ןיגב ךרד"),
  ("כביש 6", "6 שיבכ"),
  ("כביש 431", "431 שיבכ"),
  ("הרצל 12, תל אביב", "ביבא לת ,12 לצרה"),
  ("שדרות רוטשילד (צפון)", "(ןופצ) דלישטור תורדש"),
  ("דרך Ayalon", "Ayalon ךרד"),
  ("דרך Ha Shalom 3", "Ha Shalom 3 ךרד"),
  ("ז'בוטינסקי", "יקסניטוב'ז"),
  ("רמב\"ם", "ם\"במר"),
  ("הרצל...", "...לצרה"),
  ("טעינה 80%", "80% הניעט"),
  ("הנחה +10% היום", "םויה +10% החנה"),
  ("הרצל 12-14", "12-14 לצרה"),
  ("גרסה 1.0 (dev)", "(dev) 1.0 הסרג"),
  ("דרך Ayalon (North) סגורה", "הרוגס Ayalon (North) ךרד"),
  ("כביש 6 (צפון)", "(ןופצ) 6 שיבכ"),
])
def test_rtl_visual_order(logical, visual):
  assert has_rtl(logical)
  assert visual_order(logical) == visual


def test_strips_niqqud_and_bidi_controls():
  assert visual_order("שָׁלוֹם\u200f") == "םולש"
