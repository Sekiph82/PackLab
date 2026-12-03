from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_production_spec_embeds_branding_asset_and_executable_icon() -> None:
    spec = (ROOT / "tools/packaging/packlab_studio.spec").read_text(encoding="utf-8")
    assert "icon=str(icon_path)" in spec
    assert 'str(branding_path), "apps/windows-studio/assets/branding"' in spec


def test_production_spec_bundles_printable_calibration_mats() -> None:
    # PL-0501: the Studio "Save printable mat" button reads assets/calibration in the frozen app.
    spec = (ROOT / "tools/packaging/packlab_studio.spec").read_text(encoding="utf-8")
    assert '(str(root / "assets" / "calibration"), "assets/calibration")' in spec


def test_owner_scripts_use_stable_runtime_and_atomic_staging() -> None:
    deploy = (ROOT / "tools/dev/update_owner_dev_runtime.ps1").read_text(encoding="utf-8")
    launcher = (ROOT / "tools/dev/PackLabOwnerLauncher.cs").read_text(encoding="utf-8")
    bootstrap = (ROOT / "tools/dev/owner_packlab_bootstrap.py").read_text(encoding="utf-8")
    build = (ROOT / "tools/dev/build_owner_packlab_exe.ps1").read_text(encoding="utf-8")
    shortcuts = (ROOT / "tools/dev/refresh_owner_packlab_shortcuts.ps1").read_text(encoding="utf-8")
    post = (ROOT / "tools/dev/post_codex_owner_dev_refresh.ps1").read_text(encoding="utf-8")
    policy = (
        ROOT / "coordination/sessions/M16-C001/OWNER_DEV_POST_CODEX_REFRESH_POLICY_V01.md"
    ).read_text(encoding="utf-8")
    assert "uv sync --locked" in deploy
    assert "ls-tree -r --name-only $sha" in deploy
    assert "Copy-Item -LiteralPath $source -Destination $destination -Force" in deploy
    assert "reconstruction-work|reconstruction-output|packlab-work" in deploy
    assert "OWNER_DEV_RUNTIME_READY" in deploy and "releases" in deploy
    assert "Move-Item -LiteralPath $stage -Destination $current" not in deploy
    current_refresh = (ROOT / "tools/dev/update_owner_dev_current_runtime.ps1").read_text(
        encoding="utf-8"
    )
    post = (ROOT / "tools/dev/post_codex_owner_dev_refresh.ps1").read_text(encoding="utf-8")
    assert "Copy-Item -LiteralPath $_.FullName" in current_refresh
    # the running-app refusal happens before anything is deployed or rebuilt
    assert "close PackLab first. Nothing was changed." in post
    guard = "if (Test-PackLabRunning) { throw"
    launcher_swap = post.index("& (Join-Path $PSScriptRoot 'build_owner_packlab_exe.ps1')")
    assert post.index(guard) < post.index(
        "& (Join-Path $PSScriptRoot 'update_owner_dev_runtime.ps1')"
    )
    # checked again right before the launcher is replaced (the point of no return)
    assert post.rindex(guard) < launcher_swap and post.rindex(guard) > post.index(guard)
    title_check = "$_.ProcessName -like 'python*' -and $_.MainWindowTitle -like 'PackLab Studio*'"
    assert title_check in post and title_check in current_refresh
    assert post.index("refresh_owner_packlab_shortcuts.ps1") < post.index(
        "update_owner_dev_current_runtime.ps1"
    )
    assert "sourcePathsBase64" in deploy and "base64.b64decode" in deploy
    assert "owner_packlab_bootstrap.py" in launcher
    assert "__PACKLAB_OWNER_ROOT__" in launcher
    assert "ResolveOwnerRoot()" in launcher
    assert 'Path.Combine(executableDirectory, "PackLab", "OwnerDev")' in launcher
    assert "Directory.Exists(desktopOwnerRoot)" in launcher
    assert 'Path.Combine(ownerRoot, "current")' in launcher
    assert 'String.Equals(directoryName, "launcher"' in launcher
    assert "LOCALAPPDATA" not in launcher
    assert "DesktopDirectory" in build and "DesktopDirectory" in post
    assert "FindVisibleStudioDescendant" in launcher and "System.Management" in build
    assert "manifest_path=" in launcher and "exception_path=" in launcher
    assert '"pythonw.exe"' in launcher
    assert 'run_module("packlab_studio"' in bootstrap
    assert 'runtime_root.name == "current" and runtime_root.parent.name == "OwnerDev"' in bootstrap
    assert "not (immutable_release or project_current)" in bootstrap
    assert "WaitForExit(200)" in launcher and "StartupStabilitySeconds = 10" in launcher
    assert "early_child_exit" in launcher and "MessageBox.Show" in launcher
    assert "powershell.exe" not in launcher.lower()
    assert "/target:winexe" in build and "/win32icon" in build
    assert "OWNER_DEV_LAUNCHER_BUILT" in build and "GUI_ICON_OK" in build
    assert "OWNER_DEV_LAUNCHER_REUSED" in build and "PackLab.build.json" in build
    assert "ExpectedSourceCommit" in launcher and "runtime_id" in launcher
    assert "OWNER_DEV_EXE_READY" in shortcuts
    assert "MoveFileEx" in shortcuts and "PackLab.lnk" in shortcuts
    assert "--no-install-project" in deploy
    assert "owner_packlab_bootstrap.py" in deploy
    post = (ROOT / "tools/dev/post_codex_owner_dev_refresh.ps1").read_text(encoding="utf-8")
    assert "rev-parse HEAD" in post and "runtimeFields" in post
    assert " OWNER_DEV_EXE_READY" in post or "OWNER_DEV_EXE_READY" in post
    assert "OWNER_DEV_READY" not in post
    assert "OWNER_DEV_EXE_READY" in policy
    assert "GUI-subsystem" in policy and "PackLab.exe" in policy
    assert "PACKLAB_OWNERDEV_DIAGNOSTICS" in launcher
    assert "a4a655fc92796413130633703602885671f5b1a0773d045ebc79d6bd522c7fc1" in build
    assert "SHChangeNotify" in shortcuts
    assert "Taskband" not in shortcuts and "Explorer" not in shortcuts


def test_runtime_manifest_contract_excludes_owner_local_paths() -> None:
    scripts = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "tools/dev").glob("*.ps1")
        if path.name != "post_task_safe_sync.ps1"
    )
    assert "source_commit = $sha" in scripts
    assert "icon_sha256 = $iconHash" in scripts
    assert "smoke_status = 'PASS'" in scripts
    assert not re.search(r"C:\\Users\\[^\s\"']+", scripts, re.IGNORECASE)
    assert (
        json.loads((ROOT / "apps/windows-studio/assets/branding/icon_manifest.json").read_text())[
            "schema_version"
        ]
        == 1
    )


def test_owner_bootstrap_accepts_matching_project_current_runtime(tmp_path: Path) -> None:
    owner_root = tmp_path / "OwnerDev"
    runtime_root = owner_root / "current"
    source_commit = "a" * 40
    runtime_id = source_commit + "-" + "b" * 32
    (runtime_root / "apps/windows-studio/src").mkdir(parents=True)
    (runtime_root / "core/src").mkdir(parents=True)
    bootstrap = ROOT / "tools/dev/owner_packlab_bootstrap.py"
    (runtime_root / "tools/dev").mkdir(parents=True)
    shutil.copyfile(bootstrap, runtime_root / "tools/dev/owner_packlab_bootstrap.py")
    (runtime_root / "owner-dev-runtime.json").write_text(
        json.dumps({"source_commit": source_commit, "runtime_id": runtime_id}),
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PACKLAB_OWNERDEV_SOURCE_SHA"] = source_commit
    env["PACKLAB_OWNERDEV_RUNTIME_ID"] = runtime_id
    result = subprocess.run(
        [sys.executable, "-S", str(runtime_root / "tools/dev/owner_packlab_bootstrap.py")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "OWNER DEV launcher/runtime identity mismatch" not in result.stderr
    assert "ImportError: No module named packlab_studio" in result.stderr

    env["PACKLAB_OWNERDEV_RUNTIME_ID"] = "c" * 40 + "-" + "d" * 32
    mismatch = subprocess.run(
        [sys.executable, "-S", str(runtime_root / "tools/dev/owner_packlab_bootstrap.py")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert mismatch.returncode != 0
    assert "OWNER DEV launcher/runtime identity mismatch" in mismatch.stderr


def test_native_launcher_build_and_runtime_failure_paths(tmp_path: Path) -> None:
    if not shutil.which("powershell.exe"):
        return
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    if not csc.is_file():
        csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"
    assert csc.is_file(), "V09 requires an already-installed Windows C# compiler"
    desktop = tmp_path / "Desktop with spaces"
    owner_root = desktop / "PackLab" / "OwnerDev"
    embedded_owner_root = tmp_path / "Local AppData decoy" / "PackLab" / "OwnerDev"
    runtime_id = "a" * 40 + "-" + "b" * 32
    release = owner_root / "releases" / runtime_id
    icon = release / "apps/windows-studio/assets/branding/PackLab.ico"
    icon.parent.mkdir(parents=True)
    icon.write_bytes((ROOT / "apps/windows-studio/assets/branding/PackLab.ico").read_bytes())
    lock_bytes = b"test locked dependencies\n"
    (release / "uv.lock").write_bytes(lock_bytes)
    lock_digest = hashlib.sha256(lock_bytes).hexdigest()
    build = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-File",
            str(ROOT / "tools/dev/build_owner_packlab_exe.ps1"),
            "-RepositoryRoot",
            str(ROOT),
            "-OwnerRoot",
            str(owner_root),
            "-SourceCommit",
            "a" * 40,
            "-RuntimeId",
            runtime_id,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert build.returncode == 0, build.stdout + build.stderr
    assert "GUI_ICON_OK" in build.stdout
    launcher = owner_root / "launcher/PackLab.exe"
    assert launcher.is_file() and launcher.stat().st_size > 20_000
    first_launcher = launcher.read_bytes()
    repeated_build = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-File",
            str(ROOT / "tools/dev/build_owner_packlab_exe.ps1"),
            "-RepositoryRoot",
            str(ROOT),
            "-OwnerRoot",
            str(owner_root),
            "-SourceCommit",
            "a" * 40,
            "-RuntimeId",
            runtime_id,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert repeated_build.returncode == 0, repeated_build.stdout + repeated_build.stderr
    assert "OWNER_DEV_LAUNCHER_REUSED" in repeated_build.stdout
    assert launcher.read_bytes() == first_launcher
    digest = hashlib.sha256(icon.read_bytes()).hexdigest()
    (release / "owner-dev-runtime.json").write_text(
        json.dumps(
            {
                "source_commit": "a" * 40,
                "runtime_id": runtime_id,
                "uv_lock_sha256": lock_digest,
                "studio_version": "0.1.0",
                "python_version": "Python 3.12.10",
                "smoke_status": "PASS",
                "icon_sha256": digest,
            }
        ),
        encoding="utf-8",
    )
    programs = tmp_path / "Start Menu with spaces"
    desktop.mkdir(exist_ok=True)
    obsolete = desktop / "PackLab.lnk"
    obsolete.write_bytes(b"obsolete owner shortcut")
    unrelated = desktop / "PackLab 3D.lnk"
    unrelated.write_bytes(b"unrelated shortcut")
    environment = os.environ.copy()
    environment["PACKLAB_OWNERDEV_DESKTOP_OVERRIDE"] = str(desktop)
    environment["PACKLAB_OWNERDEV_PROGRAMS_OVERRIDE"] = str(programs)
    deployed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-File",
            str(ROOT / "tools/dev/refresh_owner_packlab_shortcuts.ps1"),
            "-OwnerRoot",
            str(owner_root),
            "-RuntimeId",
            runtime_id,
        ],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert deployed.returncode == 0, deployed.stdout + deployed.stderr
    desktop_exe = desktop / "PackLab.exe"
    assert desktop_exe.read_bytes() == launcher.read_bytes()
    assert not obsolete.exists()
    assert unrelated.read_bytes() == b"unrelated shortcut"
    assert "OWNER_DEV_EXE_READY " + "a" * 40 + " " + runtime_id in deployed.stdout
    assert (programs / "PackLab/PackLab.lnk").is_file()

    test_launcher = desktop / "PackLab.exe"
    test_source = tmp_path / "PackLabOwnerLauncher.test.cs"
    test_source.write_text(
        (ROOT / "tools/dev/PackLabOwnerLauncher.cs")
        .read_text(encoding="utf-8")
        .replace("__PACKLAB_SOURCE_COMMIT__", "a" * 40)
        .replace("__PACKLAB_RUNTIME_ID__", runtime_id)
        .replace(
            "__PACKLAB_OWNER_ROOT__",
            str(embedded_owner_root).replace("\\", "\\\\"),
        ),
        encoding="utf-8",
    )
    compile_test = subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:winexe",
            "/define:OWNERDEV_TEST",
            f"/out:{test_launcher}",
            f"/win32icon:{ROOT / 'apps/windows-studio/assets/branding/PackLab.ico'}",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Management.dll",
            str(test_source),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert compile_test.returncode == 0, compile_test.stdout + compile_test.stderr

    local_app_data = embedded_owner_root.parents[1]
    result_file = tmp_path / "native error dialog result.txt"
    environment = os.environ.copy()
    environment["LOCALAPPDATA"] = str(local_app_data)
    environment["PACKLAB_OWNERDEV_TEST_RESULT"] = str(result_file)
    missing = subprocess.run([str(test_launcher)], env=environment, check=False, timeout=5)
    assert missing.returncode == 1
    assert "dialog_shown=true" in result_file.read_text(encoding="utf-8")
    logs = list((owner_root / "logs").glob("startup-*.log"))
    assert logs and "reason=launcher_failure" in logs[0].read_text(encoding="utf-8")
    assert str(owner_root) in logs[0].read_text(encoding="utf-8")
    assert not (embedded_owner_root / "logs").exists()

    runtime_id = "a" * 40 + "-" + "b" * 32
    release_runtime = owner_root / "current"
    release_runtime.mkdir(parents=True, exist_ok=True)
    (release_runtime / "uv.lock").write_bytes(lock_bytes)
    pythonw = release_runtime / ".venv/Scripts/pythonw.exe"
    pythonw.parent.mkdir(parents=True)
    fake_child_source = tmp_path / "early_exit.cs"
    fake_child_source.write_text(
        "internal static class EarlyExit { private static int Main() { return 29; } }",
        encoding="utf-8",
    )
    fake_child_build = tmp_path / "early_exit.exe"
    fake_child = subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:winexe",
            f"/out:{fake_child_build}",
            str(fake_child_source),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert fake_child.returncode == 0, fake_child.stdout + fake_child.stderr
    shutil.copyfile(fake_child_build, pythonw)
    # Test launcher constants are replaced in a temporary source copy below.
    (release_runtime / "owner-dev-runtime.json").write_text(
        json.dumps(
            {
                "source_commit": "a" * 40,
                "runtime_id": runtime_id,
                "uv_lock_sha256": lock_digest,
                "studio_version": "0.1.0",
                "smoke_status": "PASS",
            }
        ),
        encoding="utf-8",
    )
    result_file.unlink()
    missing_bootstrap = subprocess.run(
        [str(test_launcher)], env=environment, check=False, timeout=5
    )
    assert missing_bootstrap.returncode == 1
    assert "dialog_shown=true" in result_file.read_text(encoding="utf-8")
    assert "bootstrap script is missing" in "\n".join(
        path.read_text(encoding="utf-8") for path in (owner_root / "logs").glob("startup-*.log")
    )

    bootstrap = release_runtime / "tools/dev/owner_packlab_bootstrap.py"
    bootstrap.parent.mkdir(parents=True)
    bootstrap.write_text("# fixture\n", encoding="utf-8")
    result_file.unlink()
    early = subprocess.run([str(test_launcher)], env=environment, check=False, timeout=15)
    assert early.returncode == 1
    diagnostic = result_file.read_text(encoding="utf-8")
    assert "dialog_shown=true" in diagnostic and "exit_code=29" in diagnostic, (
        diagnostic
        + "\n"
        + "\n".join(
            path.read_text(encoding="utf-8") for path in (owner_root / "logs").glob("startup-*.log")
        )
    )
    logs = list((owner_root / "logs").glob("startup-*.log"))
    assert any("reason=early_child_exit" in path.read_text(encoding="utf-8") for path in logs)

    descendant_runtime_id = "c" * 40 + "-" + "d" * 32
    descendant_release = owner_root / "current"
    descendant_python = descendant_release / ".venv/Scripts/pythonw.exe"
    descendant_python.parent.mkdir(parents=True, exist_ok=True)
    (descendant_release / "uv.lock").write_bytes(lock_bytes)
    (descendant_release / "owner-dev-runtime.json").write_text(
        json.dumps(
            {
                "source_commit": "c" * 40,
                "runtime_id": descendant_runtime_id,
                "uv_lock_sha256": lock_digest,
                "studio_version": "0.1.0",
                "smoke_status": "PASS",
            }
        ),
        encoding="utf-8",
    )
    (descendant_release / "tools/dev/owner_packlab_bootstrap.py").parent.mkdir(
        parents=True, exist_ok=True
    )
    (descendant_release / "tools/dev/owner_packlab_bootstrap.py").write_text(
        "# fixture\n", encoding="utf-8"
    )
    wrapper_source = tmp_path / "pythonw_wrapper.cs"
    wrapper_source.write_text(
        """
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
internal static class PythonwWrapper {
    [STAThread] private static void Main(string[] args) {
        if (args.Length > 0 && args[0] == "studio") {
        Form window = new Form(); window.Text = "PackLab Studio";
        Timer timer = new Timer(); timer.Interval = 12000;
        timer.Tick += delegate { timer.Stop(); window.Close(); }; timer.Start();
        Application.Run(window);
        } else {
            Process.Start(new ProcessStartInfo(Process.GetCurrentProcess().MainModule.FileName, "studio"));
        }
    }
}
""",
        encoding="utf-8",
    )
    fake_wrapper_build = tmp_path / "pythonw_wrapper.exe"
    compile_wrapper = subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:winexe",
            f"/out:{fake_wrapper_build}",
            "/reference:System.Windows.Forms.dll",
            str(wrapper_source),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert compile_wrapper.returncode == 0, compile_wrapper.stdout + compile_wrapper.stderr
    shutil.copyfile(fake_wrapper_build, descendant_python)
    descendant_launcher = desktop / "launcher with descendant.exe"
    descendant_source = tmp_path / "PackLabOwnerLauncher.descendant.cs"
    descendant_source.write_text(
        (ROOT / "tools/dev/PackLabOwnerLauncher.cs")
        .read_text(encoding="utf-8")
        .replace("__PACKLAB_SOURCE_COMMIT__", "c" * 40)
        .replace("__PACKLAB_RUNTIME_ID__", descendant_runtime_id)
        .replace(
            "__PACKLAB_OWNER_ROOT__",
            str(embedded_owner_root).replace("\\", "\\\\"),
        ),
        encoding="utf-8",
    )
    compile_descendant_launcher = subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:winexe",
            "/define:OWNERDEV_TEST",
            f"/out:{descendant_launcher}",
            f"/win32icon:{ROOT / 'apps/windows-studio/assets/branding/PackLab.ico'}",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Management.dll",
            str(descendant_source),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert compile_descendant_launcher.returncode == 0, (
        compile_descendant_launcher.stdout + compile_descendant_launcher.stderr
    )
    result_file.unlink(missing_ok=True)
    logs_before_descendant = set((owner_root / "logs").glob("startup-*.log"))
    descendant_run = subprocess.run(
        [str(descendant_launcher)], env=environment, check=False, timeout=20
    )
    assert descendant_run.returncode == 0
    assert not result_file.exists()
    assert set((owner_root / "logs").glob("startup-*.log")) == logs_before_descendant
    time.sleep(3)


def test_failed_locked_sync_preserves_previous_runtime(tmp_path: Path) -> None:
    repository = tmp_path / "clean repo with spaces"
    repository.mkdir()
    for relative in (
        "pyproject.toml",
        "uv.lock",
        "core/src",
        "apps/windows-studio/src",
        "apps/windows-studio/assets/branding",
        "schemas",
        "assets",
        "tools/dev/launch_owner_packlab.ps1",
    ):
        path = repository / relative
        if "." in path.name and not path.suffix == "":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n")
        else:
            path.mkdir(parents=True, exist_ok=True)
    for command in (
        ["git", "init", "-q", str(repository)],
        ["git", "-C", str(repository), "config", "user.email", "ownerdev-test@example.invalid"],
        ["git", "-C", str(repository), "config", "user.name", "Owner Dev Test"],
        ["git", "-C", str(repository), "add", "-A"],
        ["git", "-C", str(repository), "commit", "-qm", "fixture"],
    ):
        subprocess.run(command, check=True, capture_output=True, text=True)

    local_app_data = tmp_path / "Local AppData"
    owner_root = local_app_data / "PackLab/OwnerDev"
    existing_release = owner_root / "releases" / ("a" * 40 + "-" + "c" * 32)
    existing_release.mkdir(parents=True)
    sentinel = existing_release / "known-good.txt"
    sentinel.write_text("previous runtime stays intact")
    fake_uv = tmp_path / "uv fails.cmd"
    fake_uv.write_text("@echo off\r\nexit /b 97\r\n")
    environment = os.environ.copy()
    environment["LOCALAPPDATA"] = str(local_app_data)
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-File",
            str(ROOT / "tools/dev/update_owner_dev_runtime.ps1"),
            "-RepositoryRoot",
            str(repository),
            "-OwnerRoot",
            str(owner_root),
            "-UvPath",
            str(fake_uv),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
    assert result.returncode != 0
    assert sentinel.read_text() == "previous runtime stays intact"
    assert list((owner_root / "releases").glob("a" * 40 + "-*")) == [existing_release]


def test_compatibility_current_runtime_switch_keeps_only_current_release(tmp_path: Path) -> None:
    if not shutil.which("powershell.exe"):
        return
    probe = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            "@(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like "
            "'python*' -and $_.MainWindowTitle -like 'PackLab Studio*' }).Count",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if probe.stdout.strip() not in ("", "0"):
        pytest.skip("a PackLab Studio window is open on this machine; the switch rightly refuses")
    owner_root = tmp_path / "owner runtime with spaces"
    first_id = "a" * 40 + "-" + "b" * 32
    second_id = "c" * 40 + "-" + "d" * 32
    first_release = owner_root / "releases" / first_id
    second_release = owner_root / "releases" / second_id
    lock_bytes = b"immutable dependency lock\n"

    def make_release(release: Path, runtime_id: str, source_sha: str) -> None:
        # Releases are built just before each switch, as the refresh tool does.
        release.mkdir(parents=True)
        (release / "uv.lock").write_bytes(lock_bytes)
        (release / "owner-dev-runtime.json").write_text(
            json.dumps(
                {
                    "runtime_id": runtime_id,
                    "source_commit": source_sha,
                    "uv_lock_sha256": hashlib.sha256(lock_bytes).hexdigest(),
                    "smoke_status": "PASS",
                }
            ),
            encoding="utf-8",
        )

    make_release(first_release, first_id, "a" * 40)
    current = owner_root / "current"
    current.mkdir(parents=True)
    (current / "preserved.txt").write_text("keep prior owner runtime")

    def switch(runtime_id: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-File",
                str(ROOT / "tools/dev/update_owner_dev_current_runtime.ps1"),
                "-OwnerRoot",
                str(owner_root),
                "-RuntimeId",
                runtime_id,
            ],
            check=False,
            capture_output=True,
            text=True,
        )

    first = switch(first_id)
    assert first.returncode == 0, first.stdout + first.stderr
    assert current.is_dir() and not current.is_symlink()
    assert json.loads((current / "owner-dev-runtime.json").read_text())["runtime_id"] == first_id
    preserved = list(owner_root.glob("previous-*"))
    assert (
        len(preserved) == 1
        and (preserved[0] / "preserved.txt").read_text() == "keep prior owner runtime"
    )

    make_release(second_release, second_id, "c" * 40)
    second = switch(second_id)
    assert second.returncode == 0, second.stdout + second.stderr
    assert current.is_dir() and not current.is_symlink()
    assert json.loads((current / "owner-dev-runtime.json").read_text())["runtime_id"] == second_id
    # Only the newest rollback copy is kept (owner request 2026-11-22): it holds the first runtime.
    kept = list(owner_root.glob("previous-*"))
    assert len(kept) == 1, kept
    assert json.loads((kept[0] / "owner-dev-runtime.json").read_text())["runtime_id"] == first_id
    # Only the release that is now current is kept (owner request 2026-11-22).
    assert not first_release.exists() and (second_release / "owner-dev-runtime.json").is_file()
    unrelated = owner_root / "previous-notes"
    unrelated.mkdir()
    foreign = owner_root / "releases" / "not-a-runtime"
    foreign.mkdir()
    third_id = "e" * 40 + "-" + "f" * 32
    third_release = owner_root / "releases" / third_id
    make_release(third_release, third_id, "e" * 40)
    third = switch(third_id)
    assert third.returncode == 0, third.stdout + third.stderr
    previous_copies = list(owner_root.glob("previous-[0-9a-f]*"))
    assert len(previous_copies) == 1 and unrelated.is_dir() and foreign.is_dir()
    kept_runtime = json.loads((previous_copies[0] / "owner-dev-runtime.json").read_text())
    assert kept_runtime["runtime_id"] == second_id
    assert not second_release.exists() and third_release.is_dir()


def test_refresh_success_check_accepts_multi_line_current_output() -> None:
    """update_owner_dev_current_runtime.ps1 prints cleanup lines before READY (PR #35)."""
    if not shutil.which("powershell.exe"):
        return
    post = (ROOT / "tools/dev/post_codex_owner_dev_refresh.ps1").read_text(encoding="utf-8")
    line = next(item for item in post.splitlines() if "OWNER_DEV_CURRENT_READY" in item)
    condition = line[line.index("if (") + 4 : line.rindex(") { throw")]
    script = (
        "$LASTEXITCODE = 0; $sha = 'a' * 40; $runtimeId = $sha + '-' + ('b' * 32);"
        "$currentOutput = @('OWNER_DEV_OLD_PREVIOUS_REMOVED previous-x',"
        " 'OWNER_DEV_OLD_RELEASE_REMOVED old',"
        " ('OWNER_DEV_CURRENT_READY ' + $sha + ' ' + $runtimeId + ' C:\o\current'));"
        f"if ({condition}) {{ 'FAIL' }} else {{ 'OK' }};"
        "$currentOutput = @('OWNER_DEV_OLD_RELEASE_REMOVED old');"
        f"if ({condition}) {{ 'FAIL' }} else {{ 'OK' }}"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", script],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.split() == ["OK", "FAIL"], result.stdout + result.stderr
