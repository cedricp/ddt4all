import re


# Returns signed value from 16 bits (2 bytes)
def hex16_tosigned(value):
    return -(value & 0x8000) | (value & 0x7fff)


# Returns signed value from 8 bits (1 byte)
def hex8_tosigned(value):
    return -(value & 0x80) | (value & 0x7f)


def cleanhtml(raw_html):
    cleanr = re.compile('<.*?>')
    cleantext = re.sub(cleanr, '', raw_html)
    return cleantext


def getChildNodesByName(parent, name):
    nodes = []
    for node in parent.childNodes:
        if node.nodeType == node.ELEMENT_NODE and node.localName == name:
            nodes.append(node)
    return nodes


def getText(node):
    """All the text of an XML element, without the text of its children."""
    return ''.join(c.data for c in node.childNodes if c.nodeType in (c.TEXT_NODE, c.CDATA_SECTION_NODE))


def getChildText(parent, name):
    nodes = getChildNodesByName(parent, name)
    return getText(nodes[0]) if nodes else ''


def xmlToDict(node, skip=()):
    """Lossless copy of an XML element, for what DDT4ALL keeps but does not use."""
    js = {'tag': node.localName}
    if node.attributes.length:
        js['attributes'] = dict(node.attributes.items())
    text = getText(node)
    if text.strip():
        js['text'] = text
    children = [xmlToDict(c, skip) for c in node.childNodes
                if c.nodeType == c.ELEMENT_NODE and c.localName not in skip]
    if children:
        js['children'] = children
    return js
