import glob
from io import BytesIO
import json
import os
import xml.dom.minidom
import zipfile

from ddt4all.core.ecu.ecu_database import EcuDatabase, ZIP_VERSION_FILE
from ddt4all.core.ecu.ecu_file import EcuFile
from ddt4all.file_manager import get_dir
import ddt4all.options as options
from ddt4all.ui.utils import (
    colorConvert,
    getChildNodesByName,
    getFontColor,
    getFontXML,
    getRectangleXML,
)

_ = options.translator('ddt4all')

# Wrong CAN IDs of the DDT2000 vehicle files -> right ones.
# D5 (eCALL) of PZ1A/addressing.xml: not a 29-bit ID of the 18DAxxF1 family, and some
# adapters truncate it into a broadcast. 18DAE5F1 goes with its reply ID (18DAF1E5) and is
# what the only D5 ECU file uses (a rear inverter; the real eCALL ID is unknown).
CAN_ID_FIXES = {"27C4A31": "18DAE5F1"}

def zipConvertXML(dbfilename="ecu.zip", dbversion="", folder="."):
    """Zip the DDT2000 files of a folder."""
    zipoutput = BytesIO()

    ecus_glob = glob.glob(os.path.join(glob.escape(folder), "ecus", "*.xml"))
    imgs = []
    if os.path.exists(os.path.join(folder, "graphics")):
        for dirpath, dirs, files in os.walk(os.path.join(folder, "graphics")):
            for file in files:
                if ".gif" in file.lower():
                    imgs.append(os.path.join(dirpath, file))

    folder_29 = []
    if os.path.exists(os.path.join(folder, "$29")):
        for dirpath, dirs, files in os.walk(os.path.join(folder, "$29")):
            for file in files:
                folder_29.append(os.path.join(dirpath, file))

    folder_utt = []
    if os.path.exists(os.path.join(folder, "utt_certificates")):
        for dirpath, dirs, files in os.walk(os.path.join(folder, "utt_certificates")):
            for file in files:
                folder_utt.append(os.path.join(dirpath, file))

    if len(ecus_glob) == 0:
        print(_("Cannot zip database, no 'ecus' directory"))
        return

    ecus = []
    for e in ecus_glob:
        if 'eculist.xml' in e.lower():
            continue
        ecus.append(e)

    i = 1
    print(_("Starting conversion"))

    targetsdict = {}
    with zipfile.ZipFile(zipoutput, mode='w', compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for img in imgs:
            zf.write(img, os.path.relpath(img, folder))
        for file_29 in folder_29:
            zf.write(file_29, os.path.relpath(file_29, folder))
        for file_utt in folder_utt:
            zf.write(file_utt, os.path.relpath(file_utt, folder))
        for target in ecus:
            filename = os.path.basename(target).replace(".xml", ".json")
            print(_("Starting processing ") + target + " " + str(i) + "/" + str(len(ecus)) + _(" to ") + filename)

            i += 1
            converted = convertEcuXML(target)
            if converted is None:
                print(_("Skipping current file (cannot parse it)"))
                continue
            js, layoutjs, ecu_ident = converted
            zf.writestr(filename, js)
            zf.writestr(filename + ".layout", layoutjs)
            targetsdict[filename] = ecu_ident

        print(_("Writing database"))
        zf.writestr("db.json", str(json.dumps(targetsdict, indent=1)))
        if dbversion:
            zf.writestr(ZIP_VERSION_FILE, json.dumps({"version": dbversion}))

    print(_("Writing archive"))
    with open(dbfilename, "wb") as f:
        f.write(zipoutput.getvalue())

def convertEcuXML(xmlname):
    """Return the JSON file, its layout and its db.json entry, None if it cannot be parsed."""
    try:
        xdom = xml.dom.minidom.parse(xmlname)
    except Exception:
        return None
    layoutjs = dumpDOC(xdom.documentElement)
    if layoutjs is None:
        return None
    ecufile = EcuFile(xdom)
    return ecufile.dumpJson(), layoutjs, ecufile.dump_idents()

def dumpXML(xmlname):
    try:
        xdom = xml.dom.minidom.parse(xmlname)
        xdoc = xdom.documentElement
    except Exception:
        return None
    return dumpDOC(xdoc)

def dumpAddressing(file):
    xdom = xml.dom.minidom.parse(file)
    xdoc = xdom.documentElement
    dictionary = {}
    xml_funcs = getChildNodesByName(xdoc, u"Function")
    for func in xml_funcs:
        shortname = func.getAttribute(u"Name")
        address = func.getAttribute(u"Address")
        for name in getChildNodesByName(func, u"Name"):
            try:
                if str(name.firstChild.nodeValue).startswith("\n"):
                    longname = shortname
                else:
                    longname = name.firstChild.nodeValue
            except Exception:
                longname = shortname

            strHex = "%0.2X" % int(address)
            dictionary[strHex] = (shortname, longname)
            break
    return dictionary


def dumpThresholds(widget):
    """Colors (and sounds) of a value, not used yet."""
    thresholds = []
    for node in getChildNodesByName(widget, "Threshold"):
        threshold = {'value': node.getAttribute("Value"), 'color': colorConvert(node.getAttribute("Color"))}
        sounds = [sound.getAttribute("Name") for sound in getChildNodesByName(node, "Sound")]
        if sounds:
            threshold['sounds'] = sounds
        thresholds.append(threshold)
    return thresholds


def dumpScreen(screen):
    js_screen = {}
    js_screen['width'] = int(screen.getAttribute("Width"))
    js_screen['height'] = int(screen.getAttribute("Height"))
    js_screen['color'] = colorConvert(screen.getAttribute("Color"))
    js_screen['windowstate'] = screen.getAttribute("WindowState")

    presend = []
    for elem in getChildNodesByName(screen, u"Send"):
        delay = elem.getAttribute('Delay')
        req_name = elem.getAttribute('RequestName')
        presend.append({"Delay": delay, "RequestName": req_name})
    js_screen['presend'] = presend

    messages = [message.getAttribute("Text") for message in getChildNodesByName(screen, "Message")]
    if messages:
        js_screen['messages'] = messages

    labels = getChildNodesByName(screen, "Label")
    js_screen['labels'] = []
    for label in labels:
        label_dict = {}
        label_dict['text'] = label.getAttribute("Text")
        label_dict['color'] = colorConvert(label.getAttribute("Color"))
        # Some files have it with a typo
        label_dict['alignment'] = label.getAttribute("Alignment") or label.getAttribute("Alignement")
        label_dict['fontcolor'] = getFontColor(label)
        label_dict['bbox'] = getRectangleXML(getChildNodesByName(label, "Rectangle")[0])
        label_dict['font'] = getFontXML(label)
        js_screen['labels'].append(label_dict)

    displays = getChildNodesByName(screen, "Display")
    js_screen['displays'] = []
    for display in displays:
        display_dict = {}
        display_dict['text'] = display.getAttribute("DataName")
        display_dict['request'] = display.getAttribute("RequestName")
        display_dict['color'] = colorConvert(display.getAttribute("Color"))
        display_dict['width'] = int(display.getAttribute("Width"))
        display_dict['rect'] = getRectangleXML(getChildNodesByName(display, "Rectangle")[0])
        display_dict['font'] = getFontXML(display)
        display_dict['fontcolor'] = getFontColor(display)
        thresholds = dumpThresholds(display)
        if thresholds:
            display_dict['thresholds'] = thresholds
        js_screen['displays'].append(display_dict)

    buttons = getChildNodesByName(screen, "Button")
    js_screen['buttons'] = []
    count = 0
    for button in buttons:
        button_dict = {}
        txt = button.getAttribute("Text")
        button_dict['text'] = txt
        button_dict['uniquename'] = txt + "_%i" % count
        button_dict['rect'] = getRectangleXML(getChildNodesByName(button, "Rectangle")[0])
        button_dict['font'] = getFontXML(button)
        if getChildNodesByName(button, "Font")[0].getAttribute("Color"):
            button_dict['fontcolor'] = getFontColor(button)

        xmlmessages = getChildNodesByName(button, "Message")
        messages = []
        # Get messages
        for message in xmlmessages:
            messages.append(message.getAttribute("Text") or message.getAttribute("text"))

        button_dict['messages'] = messages

        send = getChildNodesByName(button, "Send")
        if send:
            sendlist = []
            for snd in send:
                smap = {}
                delay = snd.getAttribute("Delay")
                reqname = snd.getAttribute("RequestName")
                smap['Delay'] = delay
                smap['RequestName'] = reqname
                sendlist.append(smap)
            button_dict['send'] = sendlist

        js_screen['buttons'].append(button_dict)
        count += 1

    inputs = getChildNodesByName(screen, "Input")
    js_screen['inputs'] = []

    for input in inputs:
        input_dict = {}
        input_dict['text'] = input.getAttribute("DataName")
        input_dict['request'] = input.getAttribute("RequestName")
        color = input.getAttribute("Color")
        if not color:
            color = 0xAAAAAA
        input_dict['color'] = colorConvert(color)
        input_dict['fontcolor'] = getFontColor(input)
        input_dict['width'] = int(input.getAttribute("Width"))
        input_dict['rect'] = getRectangleXML(getChildNodesByName(input, "Rectangle")[0])
        input_dict['font'] = getFontXML(input)
        thresholds = dumpThresholds(input)
        if thresholds:
            input_dict['thresholds'] = thresholds
        js_screen['inputs'].append(input_dict)

    return js_screen


def getScreens(target):
    """Return the screen names of each category, and the (XML node, dict) of each screen.

    Different screens can have the same name: the next ones are called "name (2)", "name (3)"...
    """
    xml_screens = []
    categories = {}
    for cats in getChildNodesByName(target, u"Categories"):
        for category in getChildNodesByName(cats, u"Category"):
            category_name = category.getAttribute(u"Name")
            categories.setdefault(category_name, [])
            for screen in getChildNodesByName(category, u"Screen"):
                xml_screens.append((category_name, screen.getAttribute(u"Name"), screen))

    names = {name for _category, name, _screen in xml_screens}
    screens = {}
    for category_name, name, screen in xml_screens:
        js_screen = dumpScreen(screen)
        key = name
        count = 1
        while key in screens and screens[key][1] != js_screen:
            count += 1
            key = "%s (%i)" % (name, count)
            while key in names:
                count += 1
                key = "%s (%i)" % (name, count)
        screens.setdefault(key, (screen, js_screen))
        if key not in categories[category_name]:
            categories[category_name].append(key)
    return categories, screens


def dumpDOC(xdoc):
    target = getChildNodesByName(xdoc, u"Target")
    if not target:
        return None

    categories, screens = getScreens(target[0])
    js_screens = {name: js_screen for name, (_node, js_screen) in screens.items()}
    return json.dumps({'screens': js_screens, 'categories': categories}, indent=1)


def _dumpCanIds(file, attribute, extended):
    """Map ECU address -> CAN ID (attribute "Xid" or "Rid") of an addressing file."""
    xdoc = xml.dom.minidom.parse(file).documentElement
    dictionary = {}
    for func in getChildNodesByName(xdoc, u"Function"):
        strHex = "%0.2X" % int(func.getAttribute(u"Address"))
        for protolist in getChildNodesByName(func, u"ProtocolList"):
            for prtc in getChildNodesByName(protolist, u"Protocol"):
                for node in getChildNodesByName(prtc, u"Address"):
                    if node.getAttribute(u"Extended") == extended:
                        can_id = node.getAttribute(attribute).strip()
                        dictionary[strHex] = CAN_ID_FIXES.get(can_id, can_id)
                        break
    return dictionary


def dumpSNAT(file):
    return _dumpCanIds(file, u"Rid", "0")


def dumpSNAT_ext(file):
    return _dumpCanIds(file, u"Rid", "1")


def dumpDNAT(file):
    return _dumpCanIds(file, u"Xid", "0")


def dumpDNAT_ext(file):
    return _dumpCanIds(file, u"Xid", "1")


def dumpAddressingMaps(file):
    return {
        "addressing": dumpAddressing(file),
        "snat": dumpSNAT(file),
        "snat_ext": dumpSNAT_ext(file),
        "dnat": dumpDNAT(file),
        "dnat_ext": dumpDNAT_ext(file),
    }


def dump29BitOnly(project):
    """ECU addresses that a vehicle of projects.xml only has on 29-bit CAN IDs.

    An ECU can be declared with both an 11-bit and a 29-bit ID; Present="1" tells which
    one the vehicle really uses. Classic CAN is what the adapters use, so CAN FD only
    counts for the ECUs that have no classic CAN ID.
    """
    present = {"diagoncan": {}, "diagoncanfd": {}}
    for protocols in getChildNodesByName(project, u"ProtocolList"):
        for prtc in getChildNodesByName(protocols, u"Protocol"):
            ecus = present.get(prtc.getAttribute(u"Name").lower())
            if ecus is None:
                continue
            for fct in getChildNodesByName(prtc, u"Fct"):
                strHex = "%0.2X" % int(fct.getAttribute(u"Value"), 16)
                for node in getChildNodesByName(fct, u"Address"):
                    if node.getAttribute(u"Present") == "1":
                        ecus.setdefault(strHex, set()).add(node.getAttribute(u"Extended"))
    merged = {**present["diagoncanfd"], **present["diagoncan"]}
    return {addr for addr, extended in merged.items() if extended == {"1"}}


def prefer29Bit(maps, addresses):
    """Drop the 11-bit IDs of these addresses, when a 29-bit one exists."""
    for addr in addresses:
        if addr in maps["dnat_ext"] and addr in maps["snat_ext"]:
            maps["dnat"].pop(addr, None)
            maps["snat"].pop(addr, None)


def convertXML():
    options.ecus_dir = "./ecus"

    ecus = glob.glob("ecus/*.xml")
    ecus.remove("ecus/eculist.xml")
    i = 1

    print(_("Opening ECU Database..."))
    ecu_database = EcuDatabase()
    print(_("Starting conversion"))

    for target in ecus:
        filename = target.replace(".xml", ".json")
        filename = filename.replace("ecus/", "json/")
        print(_("Starting processing ") + target + " " + str(i) + "/" + str(len(ecus)) + _(" to ") + filename)

        i += 1
        layoutjs = dumpXML(target)
        if layoutjs is None:
            print(_("Skipping current file (cannot parse it)"))
            continue
        ecufile = EcuFile(target, True)
        js = ecufile.dumpJson()

        if js:
            jsfile = open(filename, "w")
            jsfile.write(js)
            jsfile.close()

        if layoutjs:
            jsfile = open(filename + ".layout", "w")
            jsfile.write(layoutjs)
            jsfile.close()

        target_name = filename + ".targets"
        ecu_ident = ecu_database.getTargets(ecufile.ecuname)

        js_targets = []
        for ecui in ecu_ident:
            js_targets.append(ecui.dump())

        js = json.dumps(js_targets, indent=1)
        if js:
            jsfile = open(target_name, "w")
            jsfile.write(js)
            jsfile.close()

def dumpProtocols(protocols):
    dictionary = {}
    for protocol in protocols:
        proto = getChildNodesByName(protocol, u"Protocol")
        for prtc in proto:
            test = prtc.getAttribute(u"Name")
            if test == "DoIP":
                fcts = getChildNodesByName(prtc, u"Fct")
                for fct in fcts:
                    add_doip = int(fct.getAttribute(u"Value"), 16)
                    name_doip = fct.getAttribute(u"Name")
                    # print(name_doip + " " + str(add_doip))
                    dictionary[name_doip] = add_doip
    return dictionary

def find_vehicles_folder():
    """The "vehicles" folder of DDT2000: in the current directory, or in the database chosen in the options."""
    chosen = options.configuration.get("database_path", "")
    if not os.path.exists(os.path.join("vehicles", "projects.xml")) and os.path.isdir(chosen):
        return os.path.join(chosen, "vehicles")
    return "vehicles"


def dumpVehicles(folder=None):
    folder = folder or find_vehicles_folder()
    file = os.path.join(folder, "projects.xml")
    if not os.path.exists(file):
        print(_("DataItem not found"), file)
        exit(1)
    xdom = xml.dom.minidom.parse(file)
    xdoc = xdom.documentElement
    dictionary = {}
    projects_list = []
    projects_str = "<Projects>"
    dictionary["projects"] = {}
    dictionary["projects"]["All"] = {}
    dictionary["projects"]["All"]["code"] = "ALL"
    generic = dumpAddressingMaps(os.path.join(folder, "GenericAddressing.xml"))
    # "All" gathers the addresses of every vehicle, see below
    every = {key: dict(values) for key, values in generic.items()}
    every["DoIP"] = {}
    every_29bit = set()
    dictionary["projects"]["All"].update(every)
    manufacturers = getChildNodesByName(xdoc, u"Manufacturer")
    for manufacturer in manufacturers:
        name = str(manufacturer.getElementsByTagName(u"name")[0].childNodes[0].nodeValue).lower().title()
        projects = getChildNodesByName(manufacturer, u"project")
        for project in projects:
            code = project.getAttribute(u"code")
            p_name = project.getAttribute(u"name")
            parts = []
            try:
                parts = str(project.getElementsByTagName(u"addressing")[0].childNodes[0].nodeValue).split('/')
            except Exception:
                pass
            if len(parts) == 0:
                addressing = os.path.join(folder, "GenericAddressing.xml")
            elif len(parts) == 2:
                addressing = os.path.join(folder, parts[0], parts[1])
            elif len(parts) == 3:
                addressing = os.path.join(folder, parts[0], parts[1], parts[2])
            elif len(parts) == 4:
                addressing = os.path.join(folder, parts[0], parts[1], parts[2], parts[3])
            elif len(parts) > 4:
                print(_("parts as: ") + len(parts) + _(" please review dumpVehicles def."))
                addressing = os.path.join(folder, "GenericAddressing.xml")
            else:
                raise "Error in dumpVehicles def."
            if not os.path.isfile(addressing):
                addressing = os.path.join(folder, "GenericAddressing.xml")

            project_name = "[%s] - %s %s" % (str(code).upper(), name, p_name)

            dictionary["projects"][project_name] = {}
            dictionary["projects"][project_name]["code"] = str(code).upper()
            vehicle = dumpAddressingMaps(addressing)
            vehicle["DoIP"] = dumpProtocols(getChildNodesByName(project, u"ProtocolList"))
            for key, values in vehicle.items():
                for addr, value in values.items():
                    every[key].setdefault(addr, value)
                # Vehicle files are often incomplete: the generic addresses fill the gaps,
                # otherwise the scan would skip ECUs known for this vehicle.
                dictionary["projects"][project_name][key] = {**generic.get(key, {}), **values}

            # The 11-bit ID wins when an ECU has both: drop it if the vehicle only uses 29 bits
            maps = dictionary["projects"][project_name]
            only_29bit = dump29BitOnly(project)
            every_29bit |= only_29bit
            prefer29Bit(maps, only_29bit)
            print(f'{code:18} => {addressing:40} => OK')
            projects_list.append(code)

    # No vehicle is selected with "All": use 29 bits as soon as one vehicle requires it.
    # Nearly all the ECU files of these addresses are 29-bit ones.
    prefer29Bit(every, every_29bit)

    sd = sorted(dictionary["projects"].items())
    new_dict = {"projects": {}}
    for k, v in sd:
        new_dict["projects"][k] = v
    # js = json.dumps(new_dict, ensure_ascii=False, indent=True)
    js = json.dumps(new_dict, ensure_ascii=False)
    f = open(os.path.join(get_dir("src"), "ddt4all", "resources", "projects.json"), "w", encoding="UTF-8")
    f.write(js)
    f.close()
    for p in sorted(projects_list, key=str.casefold):
        projects_str += f'<{p}/>'
    projects_str += "</Projects>"
    print(projects_str)
