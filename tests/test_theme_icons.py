"""
test_theme_icons.py — line icons stay visible on the dark theme.
"""
import pytest
from PySide6.QtWidgets import QApplication

from src.core import utils
from src.core.utils import set_icon_theme, tinted_pixmap

ICON = "resources/icons/plus.svg"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def restore_theme(qapp):
    previous = utils._active_icon_theme
    yield
    set_icon_theme(previous)


def stroke_brightness(pixmap):
    image = pixmap.toImage()
    values = [
        image.pixelColor(x, y).red()
        for x in range(image.width()) for y in range(image.height())
        if image.pixelColor(x, y).alpha() > 200
    ]
    return sum(values) / len(values)


def test_the_stroke_is_light_on_the_dark_theme(qapp):
    set_icon_theme("dark")
    assert stroke_brightness(tinted_pixmap(ICON)) > 200


def test_the_stroke_is_dark_on_the_light_theme(qapp):
    set_icon_theme("light")
    assert stroke_brightness(tinted_pixmap(ICON)) < 60


def test_changing_theme_changes_the_pixmap(qapp):
    set_icon_theme("light")
    light = tinted_pixmap(ICON)
    set_icon_theme("dark")
    assert tinted_pixmap(ICON).toImage() != light.toImage()
