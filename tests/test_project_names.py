"""
test_project_names.py — project names become folder names.

A name that resolves to "." or ".." made the folder-exists check hit the
projects directory or its parent, and the overwrite prompt then offered to
delete it.
"""
import pytest

from src.core.utils import sanitize_project_name


@pytest.mark.parametrize("name", ["", "   ", ".", "..", "...", " . ", ". ."])
def test_names_without_a_usable_folder_name_are_empty(name):
    assert sanitize_project_name(name) == ""


@pytest.mark.parametrize("name, expected", [
    ("Atrazine 2025", "Atrazine 2025"),
    ("A/B", "A_B"),
    ('x<y>:"z"', "x_y___z_"),
    ("  padded  ", "padded"),
    ("trailing dot.", "trailing dot"),
    (".hidden", ".hidden"),
])
def test_unsafe_characters_and_trailing_dots_are_removed(name, expected):
    assert sanitize_project_name(name) == expected


class TestConfiguredDataDirectory:
    def test_a_trailing_separator_does_not_discard_the_setting(self, tmp_path):
        import os
        import src.core.utils as utils

        chosen = tmp_path / "Lab" / "ZebraFET"
        (tmp_path / "Lab").mkdir()
        utils.app_settings().setValue("setup/data_dir", str(chosen) + os.sep)
        try:
            assert utils._get_base_data_dir() == str(chosen)
            assert chosen.is_dir()
        finally:
            utils.app_settings().remove("setup/data_dir")

    def test_a_missing_parent_falls_back_to_the_default(self, tmp_path):
        import src.core.utils as utils

        utils.app_settings().setValue("setup/data_dir", str(tmp_path / "gone" / "ZebraFET"))
        try:
            assert utils._get_base_data_dir() != str(tmp_path / "gone" / "ZebraFET")
        finally:
            utils.app_settings().remove("setup/data_dir")
