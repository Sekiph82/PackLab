"""PL-0505: one writer per project folder (another process, account or computer is refused)."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from packlab_studio.project import WRITER_LOCK_NAME, ProjectLockedError, ProjectManager


def _project(tmp_path: Path, name: str = "p") -> Path:
    manager = ProjectManager()
    manager.new_project(tmp_path / name, name)
    manager.close()
    return tmp_path / name


@contextmanager
def _other_process(root: Path, *, crash: bool = False) -> Iterator[subprocess.Popen[str]]:
    """Another PackLab process holding ``root`` open until the block ends."""
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys; from packlab_studio.project import ProjectManager; "
            "m = ProjectManager(); m.open_project(sys.argv[1]); print('held', flush=True); "
            "sys.stdin.read(); m.close()",
            str(root),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        yield holder
    finally:
        if crash:
            holder.kill()  # no clean close
        elif holder.stdin is not None:
            holder.stdin.close()
        holder.wait(30)


def test_another_process_is_refused_until_it_closes(tmp_path: Path) -> None:
    root = _project(tmp_path)
    manager = ProjectManager()
    with _other_process(root):
        with pytest.raises(ProjectLockedError, match="already open"):
            manager.open_project(root)
        assert manager.current is None
    manager.open_project(root)
    assert manager.current is not None and (root / WRITER_LOCK_NAME).is_file()
    manager.close()


def test_lock_is_dropped_when_the_holder_process_dies(tmp_path: Path) -> None:
    root = _project(tmp_path)
    with _other_process(root, crash=True):
        with pytest.raises(ProjectLockedError):
            ProjectManager().open_project(root)
    manager = ProjectManager()
    manager.open_project(root)
    manager.close()


def test_refused_switch_keeps_the_current_project_and_closing_releases(tmp_path: Path) -> None:
    a, b = _project(tmp_path, "a"), _project(tmp_path, "b")
    manager = ProjectManager()
    manager.open_project(a)
    manager.open_project(a)  # reopening our own project is fine
    with _other_process(b):
        with pytest.raises(ProjectLockedError):
            manager.open_project(b)
        assert manager.layout is not None and manager.layout.root == a
    manager.open_project(b)  # switching releases a
    with _other_process(a):
        pass  # a is free for another process now
    manager.close()
    with _other_process(b):
        pass


def test_new_project_is_locked_against_other_processes(tmp_path: Path) -> None:
    creator = ProjectManager()
    creator.new_project(tmp_path / "fresh", "fresh")
    holder = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from packlab_studio.project import ProjectManager, ProjectLockedError\n"
            "try:\n    ProjectManager().open_project(sys.argv[1])\n"
            "except ProjectLockedError:\n    sys.exit(3)",
            str(tmp_path / "fresh"),
        ],
        check=False,
    )
    assert holder.returncode == 3
    creator.close()


def test_manager_dropped_without_close_lets_go(tmp_path: Path) -> None:
    root = _project(tmp_path)
    manager = ProjectManager()
    manager.open_project(root)
    del manager  # never closed
    with _other_process(root):
        pass


def test_refused_new_project_keeps_the_current_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review PL0505_LOCK_V01 LOW-1: the new project's lock is taken before closing."""
    current = _project(tmp_path, "current")
    manager = ProjectManager()
    manager.open_project(current)

    def refuse(_root: Path) -> object:
        raise ProjectLockedError("project is already open elsewhere")

    monkeypatch.setattr(ProjectManager, "_acquire_writer_lock", staticmethod(refuse))
    with pytest.raises(ProjectLockedError):
        manager.new_project(tmp_path / "fresh", "fresh")
    assert manager.layout is not None and manager.layout.root == current
    monkeypatch.undo()
    manager.close()


def test_failed_close_during_new_project_releases_the_new_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review PL0505_LOCK_V01-R1 LOW-1: a failing close must not keep the new folder locked."""
    from packlab_studio import project as project_module

    manager = ProjectManager()
    manager.open_project(_project(tmp_path, "current"))

    def broken_close(self: ProjectManager, *, allow_active_jobs: bool = False) -> None:
        raise OSError("disk went away")

    monkeypatch.setattr(ProjectManager, "close", broken_close)
    with pytest.raises(OSError) as failure:
        manager.new_project(tmp_path / "fresh", "fresh")
    key = Path(project_module.os.path.normcase((tmp_path / "fresh").resolve()))
    assert key not in project_module._HELD_WRITER_LOCKS  # while the traceback is alive
    del failure
    monkeypatch.undo()
    manager.close()
