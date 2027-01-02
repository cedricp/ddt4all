import math

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

from ddt4all.ui.fonts import screen_font

PATH_PNG_ODB = ":/icons/obd.png"

def unicode(a):
    return str(a)

class ElidedLabel(widgets.QLabel):
    """Label that ends with "..." if there is no room for its text, shown whole in the tool tip.
    Its text does not limit how small the window can be, as the one of a QLabel does."""

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        return core.QSize(min(hint.width(), 60), hint.height())

    def paintEvent(self, event):
        area = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), core.Qt.ElideRight, area.width())
        self.setToolTip(self.text() if text != self.text() else "")
        painter = gui.QPainter(self)
        painter.drawText(area, int(self.alignment()) | core.Qt.TextSingleLine, text)


def disable_buttons(parent):
    """Disable every push button of a widget, e.g. when its ECU is unreachable."""
    for button in parent.findChildren(widgets.QPushButton):
        button.setEnabled(False)

def getChildNodesByName(parent, name):
    nodes = []
    for node in parent.childNodes:
        if node.nodeType == node.ELEMENT_NODE and node.localName == name:
            nodes.append(node)
    return nodes


def colorConvert(color):
    hexcolor = hex(int(color) & 0xFFFFFF)[2:].upper().zfill(6)
    redcolor = int('0x' + hexcolor[0:2], 16)
    greencolor = int('0x' + hexcolor[2:4], 16)
    bluecolor = int('0x' + hexcolor[4:6], 16)
    return 'rgb(%i,%i,%i)' % (bluecolor, greencolor, redcolor)


def getRectangleXML(xml, scale=1):
    rect = {}
    rect['left'] = int(float(xml.getAttribute("Left")) / float(scale))
    rect['top'] = int(float(xml.getAttribute("Top")) / float(scale))
    rect['height'] = int(float(xml.getAttribute("Height")) / float(scale))
    rect['width'] = int(float(xml.getAttribute("Width")) / float(scale))
    return rect


def getFontColor(xml):
    font = getChildNodesByName(xml, "Font")[0]
    if font.getAttribute("Color"):
        return colorConvert(font.getAttribute("Color"))
    else:
        return colorConvert(0xAAAAAA)


def getFontXML(xml):
    f = {}
    font = getChildNodesByName(xml, "Font")[0]
    f['name'] = font.getAttribute("Name")
    f['size'] = float(font.getAttribute("Size").replace(',', '.'))
    # Some files have it in lower case
    f['bold'] = font.getAttribute("Bold") or font.getAttribute("bold")
    f['italic'] = font.getAttribute("Italic")
    return f


def getXMLFont(xml, scale=1):
    return jsonFont(getFontXML(xml), scale)


# Automatic zoom of the ECU screens: readable text in a small window, not huge in a large one
MIN_FITTED_SCALE = 8
MAX_FITTED_SCALE = 16.5


def screen_size(screen):
    """Size of a screen of an ECU file, XML or JSON, with the elements which are a little outside."""
    if isinstance(screen, dict):
        width, height = int(screen['width']), int(screen['height'])
        boxes = [element.get('rect') or element.get('bbox') for section in ('labels', 'displays', 'inputs', 'buttons')
                 for element in screen.get(section, [])]
    else:
        width, height = int(screen.getAttribute("Width")), int(screen.getAttribute("Height"))
        boxes = [getRectangleXML(rectangle) for name in ("Label", "Display", "Input", "Button")
                 for element in getChildNodesByName(screen, name)
                 for rectangle in getChildNodesByName(element, "Rectangle")]
    right = max([box['left'] + box['width'] for box in boxes if box], default=0)
    # Some files have elements very far away, by mistake
    if width < right <= 1.5 * width:
        width = right
    return width, height


def fitted_scale(width, height, available_width, available_height, scrollbar_width):
    """Scale to see the whole width of a screen, within the limits."""
    def scale(pixels):
        # Rounded up: a little too large would show a scroll bar
        exact = math.ceil(100 * width / max(pixels, 1)) / 100
        return min(max(exact, MIN_FITTED_SCALE), MAX_FITTED_SCALE)

    fitted = scale(available_width)
    if height / fitted > available_height:
        fitted = scale(available_width - scrollbar_width)
    return fitted


# The style sheet of the application (*.qss) must not change the ECU screens, which have
# their own fonts and colors. It wins over setFont(), so all must be in the style sheets
# of the screen widgets.
SCREEN_BOX_STYLE = ("border: 1px solid #808080; border-radius: 0px; padding: 0px; "
                    "min-width: 0px; max-width: 16777215px;")


TWIPS_PER_POINT = 20


def fitFont(qfnt, height):
    """Reduce the font, by 30% at most, if a line of text is higher than its box."""
    qfnt = gui.QFont(qfnt)
    smallest = max(int(qfnt.pixelSize() * 0.7), 1)
    while qfnt.pixelSize() > smallest and gui.QFontMetrics(qfnt).height() > height + 1:
        qfnt.setPixelSize(qfnt.pixelSize() - 1)
    return qfnt


def fitLabelFont(qfnt, text, width, height):
    """Font of a label, which can have several lines. It is not changed if they never fit."""
    qfnt = fitFont(qfnt, height)
    smaller = gui.QFont(qfnt)
    for size in range(qfnt.pixelSize(), max(int(qfnt.pixelSize() * 0.7), 1) - 1, -1):
        smaller.setPixelSize(size)
        used = gui.QFontMetrics(smaller).boundingRect(0, 0, max(int(width), 1), 10000, core.Qt.TextWordWrap, text)
        if used.height() <= height + 1:
            return smaller
    return qfnt


def fontStyle(qfnt):
    return 'font-family: "%s"; font-size: %ipx; font-weight: %s; font-style: %s;' % (
        qfnt.family(), max(qfnt.pixelSize(), 1),
        "bold" if qfnt.bold() else "normal", "italic" if qfnt.italic() else "normal")


def jsonFont(fnt, scale):
    font_name, factor = screen_font(fnt['name'])
    font_size = fnt['size'] * factor
    if 'bold' in fnt:
        font_bold = fnt['bold']
    else:
        font_bold = '0'
    if 'italic' in fnt:
        font_italic = fnt['italic']
    else:
        font_italic = '0'

    weight = gui.QFont.Bold if font_bold == '1' else gui.QFont.Normal

    # The screens are in twips: 20 for each point of the font
    font_size = max(round(font_size * TWIPS_PER_POINT / float(scale)), 1)

    qfnt = gui.QFont(font_name, font_size, weight, font_italic == '1')
    qfnt.setPixelSize(font_size)
    return qfnt
