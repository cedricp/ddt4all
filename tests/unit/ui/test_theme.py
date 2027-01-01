"""Everything must be readable in both themes, whatever the mode of the system."""

from pathlib import Path
import re

from PyQt5.QtCore import QFile, Qt
from PyQt5.QtGui import QColor, QPalette
from PyQt5.QtWidgets import QListWidgetItem, QScrollBar, QStyle, QStyleFactory, QStyleOptionSlider, QToolButton
import pytest

import ddt4all.generated.resources_rc  # noqa: F401
import ddt4all.options as options
import ddt4all.ui.main_window.utils as utils
import ddt4all.ui.theme as theme

ROOT = Path(__file__).resolve().parents[3]
STYLES = {False: "qstyle.qss", True: "qstyle-d.qss"}


@pytest.fixture(autouse=True)
def restore(qapp, monkeypatch):
    """The theme is saved: do not change the config.json of the developer."""
    monkeypatch.setattr(options, "save_config", lambda: None)
    monkeypatch.setattr(options, "configuration", dict(options.configuration))
    monkeypatch.setattr(options, "dark_mode", options.dark_mode)
    palette, style = qapp.palette(), qapp.styleSheet()
    yield
    qapp.setStyleSheet(style)
    qapp.setPalette(palette)


def contrast(first, second):
    def luminance(color):
        channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in QColor(color).getRgbF()[:3]]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def read_rules(dark):
    """[(selector, {property: value})] of a style sheet."""
    text = (ROOT / "resources" / "styles" / STYLES[dark]).read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    rules = []
    for selectors, body in re.findall(r"([^{}]+)\{([^}]*)\}", text):
        properties = dict([p.strip() for p in line.split(":", 1)] for line in body.split(";") if ":" in line)
        rules += [(selector.strip(), properties) for selector in selectors.split(",")]
    return rules


def test_style_sheets_have_the_same_rules():
    light, dark = ([(selector, list(rules)) for selector, rules in read_rules(d)] for d in (False, True))
    assert light == dark


@pytest.mark.parametrize("dark", [False, True])
def test_contrast_of_the_style_sheet(dark):
    rules = read_rules(dark)
    default = dict(rules)["QWidget"]
    backgrounds = [default["background-color"], dict(rules)["QTextEdit"]["background-color"],
                   dict(rules)["QAbstractItemView"]["alternate-background-color"]]
    for selector, rule in rules:
        color = rule.get("color", default["color"])
        background = rule.get("background-color")
        if "color" in rule or (background and not re.search("indicator|separator|QScrollBar", selector)):
            for used in (backgrounds if background in (None, "transparent") else [background]):
                assert contrast(color, used) >= (4.5 if ":disabled" in selector else 7), (selector, color, used)
        border = re.search("#[0-9a-f]{6}", rule.get("border", ""))
        if border and selector != "QToolTip":
            assert min(contrast(border.group(0), used) for used in backgrounds) >= 3, selector
    handle = dict(rules)["QScrollBar::handle"]["background-color"]
    assert contrast(handle, dict(rules)["QScrollBar:vertical"]["background-color"]) >= 3


@pytest.mark.parametrize("dark", [False, True])
def test_icons_of_the_style_sheet_exist(dark):
    icons = re.findall(r'url\("?([^")]+)"?\)', str(read_rules(dark)))
    assert icons
    assert [icon for icon in icons if not QFile.exists(icon)] == []


@pytest.mark.parametrize("name", ["light", "dark"])
@pytest.mark.parametrize("orientation", [Qt.Vertical, Qt.Horizontal])
@pytest.mark.parametrize("style", ["Fusion", "default"])
def test_scroll_bars_have_visible_arrows(qapp, name, orientation, style):
    utils.set_theme_style(qapp, name)
    bar = QScrollBar(orientation)
    if style == "Fusion":
        # Used on Linux and macOS
        fusion = QStyleFactory.create("Fusion")
        fusion.setParent(bar)
        bar.setStyle(fusion)
    bar.setRange(0, 100)
    bar.resize(16, 200) if orientation == Qt.Vertical else bar.resize(200, 16)
    bar.ensurePolished()
    image = bar.grab().toImage()
    option = QStyleOptionSlider()
    bar.initStyleOption(option)
    for control in (QStyle.SC_ScrollBarAddLine, QStyle.SC_ScrollBarSubLine):
        button = bar.style().subControlRect(QStyle.CC_ScrollBar, option, control, bar)
        assert min(button.width(), button.height()) >= 14
        background = image.pixelColor(button.left() + 2, button.top() + 2)
        inside = button.adjusted(3, 3, -3, -3)
        arrow = [1 for x in range(inside.left(), inside.right() + 1) for y in range(inside.top(), inside.bottom() + 1)
                 if contrast(image.pixelColor(x, y), background) >= 7]
        assert len(arrow) >= 15


@pytest.mark.parametrize("dark", [False, True])
def test_contrast_of_the_messages(dark):
    rules = dict(read_rules(dark))
    for name, colors in theme.COLORS.items():
        for selector in ("QWidget", "QTextEdit"):
            used = contrast(colors[dark], rules[selector]["background-color"])
            assert used >= (3 if name == "border" else 5.5), (name, selector)


@pytest.mark.parametrize("system", ["#202020", "#f0f0f0"])
@pytest.mark.parametrize("name, dark", [("dark", True), ("light", False), (Qt.Checked, True), (Qt.Unchecked, False)])
def test_theme_does_not_depend_on_the_system(qapp, name, dark, system):
    qapp.setPalette(QPalette(QColor(system)))
    utils.set_theme_style(qapp, name)
    palette = qapp.palette()
    assert options.dark_mode is dark
    assert options.configuration["theme"] == ("dark" if dark else "light")
    for text, background in (("WindowText", "Window"), ("Text", "Base"), ("Text", "AlternateBase"),
                             ("ButtonText", "Button"), ("HighlightedText", "Highlight"), ("Link", "Base"),
                             ("LinkVisited", "Base"), ("ToolTipText", "ToolTipBase")):
        colors = [palette.color(getattr(QPalette, role)) for role in (text, background)]
        assert contrast(*colors) >= 7, (text, background)


def test_system_theme_follows_the_system(qapp, monkeypatch):
    for dark in (True, False):
        monkeypatch.setattr(theme, "system_is_dark", lambda default: dark)
        utils.set_theme_style(qapp, "system")
        assert (options.dark_mode, options.configuration["theme"]) == (dark, "system")
    monkeypatch.setattr(theme, "system_is_dark", lambda default: True)
    utils.follow_system()
    assert (options.dark_mode, options.configuration["theme"]) == (True, "system")
    # A theme chosen by the user is kept
    utils.set_theme_style(qapp, "light")
    utils.follow_system()
    assert options.dark_mode is False


@pytest.mark.parametrize("platform, portal, outputs, expected", [
    ("darwin", None, {"defaults": "dark"}, True),
    ("darwin", None, {}, False),
    ("linux", 1, {}, True),
    ("linux", 2, {"gsettings": "'prefer-dark'"}, False),
    ("linux", 0, {"gsettings": "'prefer-dark'"}, True),
    ("linux", None, {"gsettings": "'yaru-dark'"}, True),
    ("linux", None, {}, "default"),
])
def test_system_mode(monkeypatch, platform, portal, outputs, expected):
    monkeypatch.setattr(theme.sys, "platform", platform)
    monkeypatch.setattr(theme, "_portal_color_scheme", lambda: portal)
    monkeypatch.setattr(theme, "_output", lambda *command: outputs.get(command[0], ""))
    assert theme.system_is_dark("default") == expected


def test_system_mode_of_this_computer(qapp):
    assert isinstance(theme.system_is_dark(), bool)


def test_messages_follow_the_theme(qapp):
    utils.set_theme_style(qapp, "light")
    label = theme.ThemeLabel("<font color='red'>Error</font>")
    log = theme.ThemeTextEdit()
    log.append("<font color=orange>Warning</font>")
    log.append('<h1 style="color:blue">Title</h1>')
    for dark in (False, True, False):
        utils.set_theme_style(qapp, "dark" if dark else "light")
        assert theme.COLORS["red"][dark] in label.text()
        for name in ("orange", "blue"):
            assert theme.COLORS[name][dark] in log.toHtml()
            assert theme.COLORS[name][not dark] not in log.toHtml()
    assert log.toPlainText() == "Warning\nTitle"


@pytest.mark.parametrize("background", [(150, 50, 50), (135, 206, 235), (144, 238, 144), (60, 179, 113),
                                        (205, 92, 92), (192, 192, 192), (255, 200, 100)])
def test_text_is_readable_on_colored_items(background):
    item = QListWidgetItem("device")
    theme.set_item_background(item, *background)
    assert contrast(item.foreground().color(), item.background().color()) >= 4.5


@pytest.mark.parametrize("dark", [False, True])
def test_selected_tab_is_readable_when_disabled(dark):
    """It had the gray text of the disabled tabs on the color of the selected one."""
    rules = dict(read_rules(dark))
    selectors = list(rules)
    tab = rules["QTabBar::tab:selected:disabled"]
    assert selectors.index("QTabBar::tab:selected:disabled") > selectors.index("QTabBar::tab:disabled")
    assert contrast(tab["color"], tab["background-color"]) >= 4.5


@pytest.mark.parametrize("name", ["light", "dark"])
def test_checked_tool_buttons_have_a_plain_background(qapp, name):
    """Without a border in the style sheet, the system draws a pattern which hides the icon."""
    utils.set_theme_style(qapp, name)
    button = QToolButton()
    button.setCheckable(True)
    button.setChecked(True)
    button.resize(40, 40)
    image = button.grab().toImage()
    assert len({image.pixel(x, y) for x in range(8, 32) for y in range(8, 32)}) == 1
