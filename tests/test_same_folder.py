"""Whether two paths name the same folder."""

import os

from paths import same_folder


def test_case_and_a_trailing_separator_do_not_matter(tmp_path):
    folder = tmp_path / "Claudio"
    folder.mkdir()
    assert same_folder(str(folder), str(folder).swapcase() + os.sep)


def test_a_relative_path_is_taken_from_the_working_folder():
    assert same_folder(".", os.getcwd())


def test_different_folders_and_empty_paths_are_not_the_same():
    assert not same_folder(r"C:\Projects\One", r"C:\Projects\Two")
    assert not same_folder("", "")
    assert not same_folder(None, r"C:\Projects")
