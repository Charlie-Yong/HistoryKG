"""Unit tests for the portable dual-repo demo launcher (tools/launch_demo.py)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from tools import launch_demo


def _make_exec(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _make_fake_java(base: Path, *, exit_code: int = 0, macos_bundle: bool = False) -> Path:
    java_home = base / "Contents/Home" if macos_bundle else base
    _make_exec(
        java_home / launch_demo.JAVA_BIN,
        f"#!/bin/sh\nexit {exit_code}\n",
    )
    return base


def _make_fake_neo4j(base: Path) -> Path:
    _make_exec(base / launch_demo.NEO4J_BIN, "#!/bin/sh\nexit 0\n")
    (base / "conf").mkdir(parents=True, exist_ok=True)
    (base / "conf/server-logs.xml").write_text("<Configuration/>", encoding="utf-8")
    return base


@pytest.fixture
def simulate_java_probe(monkeypatch):
    # Test the probe's return code without executing a shell script on Windows.
    from types import SimpleNamespace

    def probe(command, **kwargs):
        assert command[-1] == "-version"
        contents = Path(command[0]).read_text(encoding="utf-8")
        return SimpleNamespace(returncode=0 if "exit 0" in contents else 1)

    monkeypatch.setattr(launch_demo.subprocess, "run", probe)


def test_no_user_path_literals_in_launcher():
    text = (launch_demo.ROOT / "tools/launch_demo.py").read_text(encoding="utf-8")
    assert "/Users/" not in text
    assert "C:\\Users\\" not in text


@pytest.mark.usefixtures('simulate_java_probe')
def test_java_stub_rejection_and_bundle_discovery(tmp_path: Path):
    stub = _make_fake_java(tmp_path / "bad-stub", exit_code=1)
    assert launch_demo.validate_java_home(stub) is None
    assert launch_demo.validate_java_home(Path("/usr")) is None

    with pytest.raises(ValueError):
        launch_demo.discover_java_home(explicit=stub, allow_system_probe=False)

    fake_root = tmp_path / "ws/HistoryKG/repo"
    fake_root.mkdir(parents=True)
    sibling_runtime = tmp_path / "ws/知识图谱/relore实际试跑/runtime"
    _make_fake_java(sibling_runtime / "jdk-21.0.13+9-jre", exit_code=0, macos_bundle=True)

    discovered = launch_demo.discover_java_home(
        env={"JAVA_HOME": str(stub)},
        root=fake_root,
        allow_system_probe=False,
    )
    assert discovered == (sibling_runtime / "jdk-21.0.13+9-jre/Contents/Home").resolve()


def test_bounded_neo4j_discovery(tmp_path: Path):
    fake_root = tmp_path / "ws/HistoryKG/repo"
    fake_root.mkdir(parents=True)
    sibling_runtime = tmp_path / "ws/知识图谱/relore实际试跑/runtime"
    neo4j_dir = _make_fake_neo4j(sibling_runtime / "neo4j-community-5.26.0")

    discovered = launch_demo.discover_neo4j_home(
        env={},
        root=fake_root,
        allow_system_probe=False,
    )
    assert discovered == neo4j_dir.resolve()


def test_non_ascii_path_creates_ascii_symlinks_and_conf(tmp_path: Path):
    cn_root = tmp_path / "中文路径/测试环境"
    neo4j_home = _make_fake_neo4j(cn_root / "neo4j-community-5.26.0")
    java_home = _make_fake_java(cn_root / "jdk-21", exit_code=0)
    neo4j_data = cn_root / "neo4j-data"
    bridge_root = tmp_path / "ascii-bridge"

    runtime = launch_demo.prepare_neo4j_runtime(
        neo4j_home,
        java_home,
        neo4j_data,
        bolt_port=7687,
        http_port=7474,
        bridge_root=bridge_root,
    )

    assert runtime["needs_ascii_bridge"] is True
    assert str(runtime["neo4j_home"]).isascii()
    assert str(runtime["java_home"]).isascii()
    assert runtime["neo4j_home"].resolve() == neo4j_home.resolve()
    assert runtime["java_home"].resolve() == java_home.resolve()

    for sub in launch_demo.RUNTIME_SUBDIRS:
        link = runtime["directories"][sub]
        assert str(link).isascii()
        assert link.resolve() == (neo4j_data / sub).resolve()
        assert (neo4j_data / sub).is_dir()

    conf_text = runtime["conf_file"].read_text(encoding="utf-8")
    assert "server.default_listen_address=127.0.0.1" in conf_text
    assert "server.bolt.enabled=true" in conf_text
    assert "server.bolt.listen_address=127.0.0.1:7687" in conf_text
    assert "server.http.enabled=true" in conf_text
    assert "server.http.listen_address=127.0.0.1:7474" in conf_text
    assert "server.https.enabled=false" in conf_text
    assert "dbms.security.auth_enabled=false" in conf_text
    assert "server.memory.heap.initial_size=256m" in conf_text
    assert "server.memory.heap.max_size=512m" in conf_text
    assert "server.memory.pagecache.size=128m" in conf_text
    assert f"server.directories.data={runtime['directories']['data'].as_posix()}" in conf_text
    assert (runtime["conf_dir"] / "server-logs.xml").is_file()
    assert runtime["env"]["LC_ALL"] == "en_US.UTF-8"
    assert runtime["env"]["LANG"] == "en_US.UTF-8"


@pytest.mark.usefixtures('simulate_java_probe')
def test_dry_run_and_cli_arg_wiring(tmp_path: Path, capsys, monkeypatch):
    ds_main = tmp_path / "itsdangerous"
    ds_extra = tmp_path / "blinker"
    ds_main.mkdir()
    (ds_main / "manifest.json").write_text("{}")
    ds_extra.mkdir()
    (ds_extra / "manifest.json").write_text("{}")
    cfg = tmp_path / "cfg.json"
    cfg.write_text('{"graph": {"neo4j_uri": "bolt://127.0.0.1:7687"}}', encoding="utf-8")
    neo4j_home = _make_fake_neo4j(tmp_path / "neo4j")
    java_home = _make_fake_java(tmp_path / "jdk")
    neo4j_data = tmp_path / "data"

    monkeypatch.setattr(launch_demo, "is_port_open", lambda *_args, **_kwargs: False)

    rc = launch_demo.main([
        "--dataset", str(ds_main),
        "--extra-dataset", str(ds_extra),
        "--config", str(cfg),
        "--neo4j-home", str(neo4j_home),
        "--java-home", str(java_home),
        "--neo4j-data", str(neo4j_data),
        "--bolt-port", "7787",
        "--http-port", "7574",
        "--port", "8601",
        "--skip-load",
        "--dry-run",
    ])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dataset"] == str(ds_main.resolve())
    assert payload["extra_datasets"] == [str(ds_extra.resolve())]
    assert payload["port"] == 8601
    assert payload["bolt_port"] == 7787
    assert payload["http_port"] == 7574
    assert "--skip-load" in payload["serve_command"]
    assert "--extra-dataset" in payload["serve_command"]

    monkeypatch.setattr(launch_demo, "_default_extra_dataset", lambda: ds_extra)
    rc2 = launch_demo.main([
        "--dataset", str(ds_main),
        "--no-extra-datasets",
        "--config", str(cfg),
        "--neo4j-home", str(neo4j_home),
        "--java-home", str(java_home),
        "--neo4j-data", str(neo4j_data),
        "--dry-run",
    ])
    assert rc2 == 0
    payload2 = json.loads(capsys.readouterr().out)
    assert payload2["extra_datasets"] == []
    assert "--extra-dataset" not in payload2["serve_command"]


def test_started_by_self_lifecycle_respects_existing_neo4j(tmp_path: Path, monkeypatch):
    ds_main = tmp_path / "itsdangerous"
    ds_main.mkdir()
    (ds_main / "manifest.json").write_text("{}")
    cfg = tmp_path / "cfg.json"
    cfg.write_text('{"graph": {"neo4j_uri": "bolt://127.0.0.1:7687"}}', encoding="utf-8")
    neo4j_home = _make_fake_neo4j(tmp_path / "中文/neo4j")
    java_home = _make_fake_java(tmp_path / "中文/jdk")
    neo4j_data = tmp_path / "中文/neo4j-data"
    bridge_root = tmp_path / "bridge"

    monkeypatch.setattr(launch_demo, "verify_bolt", lambda port: None)
    # Exercise the start/stop launcher branch on every OS. Windows console has its own test.
    if os.name == "nt":
        monkeypatch.setattr(launch_demo, "NEO4J_BIN", "bin/neo4j")
        _make_fake_neo4j(neo4j_home)

    # Case 1: Port already listening -> reuse existing instance, never stop even with flag
    calls = []

    def fake_run_reuse(cmd, **kwargs):
        if list(cmd)[-1] == "-version":
            class _JavaRes:
                returncode = 0

            return _JavaRes()
        calls.append((cmd, kwargs.get("env", {})))

        class _Res:
            returncode = 0

        return _Res()

    monkeypatch.setattr(launch_demo, "is_port_open", lambda *_a, **_kw: True)
    monkeypatch.setattr(launch_demo.subprocess, "run", fake_run_reuse)

    rc = launch_demo.main([
        "--dataset", str(ds_main),
        "--no-extra-datasets",
        "--config", str(cfg),
        "--neo4j-home", str(neo4j_home),
        "--java-home", str(java_home),
        "--neo4j-data", str(neo4j_data),
        "--stop-neo4j-on-exit",
    ])
    assert rc == 0
    assert len(calls) == 1
    assert "tools.serve_frozen" in calls[0][0]

    # Case 2: Not listening initially -> start by self -> stop on exit when flag passed
    calls.clear()
    port_state = {"open": False}

    def fake_port_open(*_a, **_kw):
        return port_state["open"]

    def fake_run_self(cmd, **kwargs):
        if list(cmd)[-1] == "-version":
            class _JavaRes:
                returncode = 0

            return _JavaRes()
        calls.append((list(cmd), dict(kwargs.get("env", {}))))
        if len(cmd) >= 2 and cmd[1] == "start":
            port_state["open"] = True
        elif len(cmd) >= 2 and cmd[1] == "stop":
            port_state["open"] = False

        class _Res:
            returncode = 0
            stdout = ""
            stderr = ""

        return _Res()

    orig_prepare = launch_demo.prepare_neo4j_runtime

    def patched_prepare(*args, **kwargs):
        kwargs["bridge_root"] = bridge_root
        return orig_prepare(*args, **kwargs)

    monkeypatch.setattr(launch_demo, "is_port_open", fake_port_open)
    monkeypatch.setattr(launch_demo, "prepare_neo4j_runtime", patched_prepare)
    monkeypatch.setattr(launch_demo.subprocess, "run", fake_run_self)

    rc2 = launch_demo.main([
        "--dataset", str(ds_main),
        "--no-extra-datasets",
        "--config", str(cfg),
        "--neo4j-home", str(neo4j_home),
        "--java-home", str(java_home),
        "--neo4j-data", str(neo4j_data),
        "--stop-neo4j-on-exit",
    ])
    assert rc2 == 0
    assert len(calls) == 3
    assert calls[0][0][-1] == "start"
    assert calls[0][1]["NEO4J_HOME"] == str(bridge_root / "neo4j-home")
    assert calls[0][1]["JAVA_HOME"] == str(bridge_root / "java-home")
    assert calls[0][1]["NEO4J_CONF"] == str(bridge_root / "conf")
    assert os.path.basename(calls[0][0][0]) == "neo4j"
    assert "tools.serve_frozen" in calls[1][0]
    assert calls[2][0][-1] == "stop"

    # Case 3: Not listening initially, WITHOUT --stop-neo4j-on-exit -> leaves Neo4j running
    calls.clear()
    port_state["open"] = False
    rc3 = launch_demo.main([
        "--dataset", str(ds_main),
        "--no-extra-datasets",
        "--config", str(cfg),
        "--neo4j-home", str(neo4j_home),
        "--java-home", str(java_home),
        "--neo4j-data", str(neo4j_data),
    ])
    assert rc3 == 0
    assert [c[0][-1] for c in calls if "tools.serve_frozen" not in c[0]] == ["start"]


def test_preflight_missing_data_points_to_public_command(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        launch_demo.main(["--dataset", str(tmp_path), "--dry-run"])
    assert exc.value.code != 0
    error = capsys.readouterr().err
    assert "manifest.json" in error and "tools.verify_public_demo" in error


def test_windows_console_owns_only_its_process(tmp_path, monkeypatch):
    from types import SimpleNamespace

    calls = []
    child = SimpleNamespace(pid=124, poll=lambda: None)
    monkeypatch.setattr(launch_demo, "NEO4J_BIN", "bin/neo4j.bat")
    monkeypatch.setattr(launch_demo.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(launch_demo, "verify_bolt", lambda port: calls.append(port))
    monkeypatch.setattr(launch_demo, "is_port_open", lambda *_: bool(calls))

    def spawn(cmd, **kwargs):
        calls.append(cmd)
        return child

    monkeypatch.setattr(launch_demo.subprocess, "Popen", spawn)
    monkeypatch.setattr(launch_demo.subprocess, "run", lambda cmd, **_: calls.append(cmd))
    started, runtime = launch_demo.ensure_neo4j_running(
        neo4j_home=_make_fake_neo4j(tmp_path / "neo"),
        java_home=tmp_path / "jdk", neo4j_data=tmp_path / "data",
        bridge_root=tmp_path / "bridge", bolt_port=18687, http_port=18474,
    )
    assert started and calls[0][-1] == "console" and calls[1] == 18687
    launch_demo.stop_neo4j(runtime)
    assert calls[-1][:3] == ["taskkill.exe", "/PID", "124"]


def test_public_archives_and_query(tmp_path):
    from tools.verify_public_demo import verify

    result = verify(tmp_path)
    assert result["archives"]["flask_frozen"]["evidence"] == 333
    assert result["archives"]["flask_extended"]["evidence"] == 741
    assert result["trace"]["pr"] == "PR#6096"
    assert result["trace"]["commit"].startswith("05e9c6bd")
