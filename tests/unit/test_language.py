import json

import pytest

import ddt4all.options as options

QtCore = pytest.importorskip("PyQt5.QtCore")


class System:
    def __init__(self, languages):
        self.languages = languages

    def system(self):
        return self

    def uiLanguages(self):
        return self.languages


@pytest.fixture
def config(monkeypatch, tmp_path):
    def write(lang, system):
        monkeypatch.setenv("LANG", "en_US")
        monkeypatch.setattr(options, "_system_language", None)
        monkeypatch.setattr(options, "_current_translation", options._current_translation)
        monkeypatch.setattr(options, "configuration", dict(options.configuration))
        monkeypatch.setattr(options, "get_config_dir", lambda: tmp_path)
        monkeypatch.setattr(QtCore, "QLocale", System(system))
        if lang:
            (tmp_path / "config.json").write_text(json.dumps({"lang": lang}), encoding="utf-8")
        return tmp_path / "config.json"
    return write


@pytest.mark.parametrize("system, expected", [
    (["fr-FR", "en-US"], "fr"),
    (["pt-BR"], "pt"),
    (["uk-UA"], "uk_UA"),
    (["zh-Hans-CN"], "zh_CN"),
    (["en-GB", "fr-FR"], "en_US"),
    (["nb-NO", "de-DE"], "de"),
    (["nb-NO"], "en_US"),
    (["C"], "en_US"),
])
def test_default_is_the_language_of_the_system(config, system, expected):
    config("default", system)
    options.load_configuration()

    assert options.current_language() == expected


def test_default_translates_and_survives_another_language(config):
    config("default", ["fr-FR"])
    assert options.translator("ddt4all")("Yes") == "Oui"

    # LANG is now the one of the chosen language, not the one of the system
    config_file = options.get_config_dir() / "config.json"
    config_file.write_text('{"lang": "de"}', encoding="utf-8")
    assert options.translator("ddt4all")("Yes") == "Ja"
    config_file.write_text('{"lang": "default"}', encoding="utf-8")
    assert options.translator("ddt4all")("Yes") == "Oui"


def test_chosen_language_wins_over_the_system(config):
    config("en_US", ["fr-FR"])

    assert options.translator("ddt4all")("Yes") == "Yes"


def test_new_configuration_follows_the_system(config):
    config_file = config(None, ["fr-FR"])
    options.load_configuration()

    assert json.loads(config_file.read_text(encoding="utf-8"))["lang"] == "default"
    assert options.current_language() == "fr"
