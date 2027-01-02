# -*- coding: utf-8 -*-
"""
cmd_macros.py — ddt4all **master** plugin (>= 3.1)
====================================================

Runs the **DDT2000 macros** (``.txt`` and ``.cmd`` files, format **compatible
with the pyren3 macros**) from the ddt4all GUI, on the ELM connection ddt4all
already has open — no serial port is reopened.

The name is deliberately **neutral**: the ``.cmd`` format comes from DDT2000
(Renault + Dacia), the bundled macros target Renault ECUs, and the engine
imposes no brand — the addressing follows the tables of the vehicle loaded in
ddt4all. A macro is only playable if its ECU exists on that vehicle.
"""

import sys
from pathlib import Path

from .cmd_macros_lib.cmd_ui import run_dialog

from .cmd_macros_lib.ddt4all_adapter import Ddt4allContext

_CONTEXT = Ddt4allContext()
_ = (_CONTEXT.options.translator('ddt4all')
     if _CONTEXT.options is not None and hasattr(_CONTEXT.options, 'translator')
     else (lambda text: text))
N_ = getattr(_CONTEXT.options, 'N_', lambda text: text)


plugin_name = N_("DDT2000 command macros (.cmd)")
category = N_("Macros")
# an ELM connection is required: ddt4all asks for it before running
need_hw = True


def _library_dir():
    if getattr(sys, "frozen", False):
        if sys.platform == "darwin":
            return (
                Path(sys.executable).resolve().parent.parent
                / "Resources"
                / "ddt4all"
                / "plugins"
                / "cmd_macros_lib"
            )
        return (
            Path(getattr(sys, "_MEIPASS"))
            / "ddt4all"
            / "plugins"
            / "cmd_macros_lib"
        )

    return Path(__file__).resolve().parent / "cmd_macros_lib"


def plugin_entry():
    """Called by ddt4all when the user clicks the plugin."""
    run_dialog(str(_library_dir()), title=_("DDT2000 command macros (.cmd)"))
