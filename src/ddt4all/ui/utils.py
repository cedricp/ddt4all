import sys

import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

PATH_PNG_ODB = ":/icons/odb.png"

def unicode(a):
    return str(a)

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
    font = getChildNodesByName(xml, "Font")[0]
    font_name = font.getAttribute("Name")
    font_size = float(font.getAttribute("Size").replace(',', '.'))
    if sys.platform[:3] == "dar":
        font_name = "Arial"
        font_size = 11
    font_bold = font.getAttribute("Bold") or font.getAttribute("bold")
    font_italic = font.getAttribute("Italic")

    weight = gui.QFont.Bold if font_bold == '1' else gui.QFont.Normal

    font_size: float = font_size / float(scale) * 14.
    qfnt = gui.QFont(font_name, int(font_size), weight, font_italic == '1')
    qfnt.setPixelSize(int(font_size))
    return qfnt


# The style sheet of the application (*.qss) must not change the ECU screens, which have
# their own fonts and colors. It wins over setFont(), so all must be in the style sheets
# of the screen widgets.
SCREEN_BOX_STYLE = ("border: 1px solid #808080; border-radius: 0px; padding: 0px; "
                    "min-width: 0px; max-width: 16777215px;")


def fontStyle(qfnt):
    return 'font-family: "%s"; font-size: %ipx; font-weight: %s; font-style: %s;' % (
        qfnt.family(), max(qfnt.pixelSize(), 1),
        "bold" if qfnt.bold() else "normal", "italic" if qfnt.italic() else "normal")


def jsonFont(fnt, scale):
    font_name = fnt['name']
    font_size = fnt['size']
    if sys.platform[:3] == "dar":
        font_name = "Arial"
        font_size = 11
    if 'bold' in fnt:
        font_bold = fnt['bold']
    else:
        font_bold = '0'
    if 'italic' in fnt:
        font_italic = fnt['italic']
    else:
        font_italic = '0'

    weight = gui.QFont.Bold if font_bold == '1' else gui.QFont.Normal

    font_size = int(font_size / float(scale) * 14.)

    qfnt = gui.QFont(font_name, font_size, weight, font_italic == '1')
    qfnt.setPixelSize(font_size)
    return qfnt
