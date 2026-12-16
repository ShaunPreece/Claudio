"""What a project window holds for its folder, and what its title learns from
it: which window on the folder it is, and whether another folder of the same
name is open. Locks taken through separate handles conflict within one process
as they do across processes, so one test process can stand for several
windows."""

import os

import pytest

import locks


pytestmark = pytest.mark.usefixtures("lock_folder")


def _folder(tmp_path, *parts):
    path = tmp_path.joinpath("projects", *parts)
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def test_the_first_window_on_a_folder_is_plain(tmp_path):
    claim = locks.claim_folder(_folder(tmp_path, "Hydra"))
    try:
        assert (claim.number, claim.clash) == (1, False)
    finally:
        claim.release()


def test_further_windows_on_a_folder_take_the_lowest_free_number(tmp_path):
    hydra = _folder(tmp_path, "Hydra")
    first = locks.claim_folder(hydra)
    assert locks.claim_folder(hydra) is None
    second = locks.claim_another_window(hydra)
    third = locks.claim_another_window(hydra)
    try:
        assert (second.number, third.number) == (2, 3)
        # Another window on the same folder is the same project, not a clash.
        assert not second.clash
        second.release()
        again = locks.claim_another_window(hydra)
        assert again.number == 2
        again.release()
    finally:
        for claim in (first, third):
            claim.release()


def test_a_closed_first_window_frees_the_folder(tmp_path):
    hydra = _folder(tmp_path, "Hydra")
    locks.claim_folder(hydra).release()
    claim = locks.claim_folder(hydra)
    assert claim is not None
    claim.release()


def test_a_different_folder_of_the_same_name_is_a_clash(tmp_path):
    work = locks.claim_folder(_folder(tmp_path, "Work", "App"))
    # "app" is said as "App" is, so it is the same name.
    old = locks.claim_folder(_folder(tmp_path, "Old", "app"))
    try:
        assert not work.clash
        assert old.clash
    finally:
        work.release()
        old.release()


def test_a_folder_name_outside_ascii_is_claimed_and_read_back(tmp_path):
    # Cyrillic is outside cp1252, and "é" inside it but not ASCII, so a lock
    # file in the locale's code page refuses the first and reads the second
    # back as another folder, a clash with itself.
    for name in ("пример", "Café"):
        folder = _folder(tmp_path, name)
        first = locks.claim_folder(folder)
        second = locks.claim_another_window(folder)
        try:
            assert not first.clash
            assert not second.clash
        finally:
            first.release()
            second.release()


def test_a_clash_ends_when_the_other_folder_closes(tmp_path):
    work_app = _folder(tmp_path, "Work", "App")
    work = locks.claim_folder(work_app)
    old = locks.claim_folder(_folder(tmp_path, "Old", "App"))
    old.release()
    work.release()
    again = locks.claim_folder(work_app)
    try:
        assert not again.clash
    finally:
        again.release()


def test_the_holder_pid_is_still_readable(tmp_path):
    hydra = _folder(tmp_path, "Hydra")
    claim = locks.claim_folder(hydra)
    try:
        assert locks.FolderLock(hydra).holder_pid() == str(os.getpid())
    finally:
        claim.release()


def test_moving_to_a_subfolder_of_the_same_name_is_no_clash(tmp_path):
    code = _folder(tmp_path, "Code")
    old = locks.claim_folder(code)
    new = locks.claim_folder(os.path.join(code, "Code"), replacing=old)
    old.release()
    try:
        assert not new.clash
    finally:
        new.release()


def test_a_refused_move_keeps_the_name_place(tmp_path):
    hydra = _folder(tmp_path, "Hydra")
    other = locks.claim_folder(hydra)
    mine = locks.claim_folder(_folder(tmp_path, "Old", "App"))
    try:
        assert locks.claim_folder(hydra, replacing=mine) is None
        rival = locks.claim_folder(_folder(tmp_path, "Work", "App"))
        assert rival.clash
        rival.release()
    finally:
        other.release()
        mine.release()
