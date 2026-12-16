"""Portable dual-repo demo launcher for Neo4j 5.26 + HistoryKG workbench."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT.parent
JAVA_BIN = "bin/java.exe" if os.name == "nt" else "bin/java"
NEO4J_BIN = "bin/neo4j.bat" if os.name == "nt" else "bin/neo4j"
RUNTIME_SUBDIRS = ("data", "logs", "run", "import", "plugins")


def _default_dataset() -> Path:
    return WORKSPACE_ROOT / "local/datasets/itsdangerous"


def _default_extra_dataset() -> Path:
    return WORKSPACE_ROOT / "local/datasets/blinker"


def _default_config() -> Path:
    local_cfg = WORKSPACE_ROOT / "local/itsdangerous.local.json"
    if local_cfg.is_file():
        return local_cfg
    return ROOT / "demo/final/itsdangerous.example.json"


def _default_neo4j_data() -> Path:
    local_dir = WORKSPACE_ROOT / "local"
    if local_dir.is_dir():
        return local_dir / "neo4j"
    return ROOT / ".local/neo4j"


def _bounded_probe_roots(root: Path = ROOT) -> list[Path]:
    workspace = root.parent
    sibling_kg = workspace.parent / "知识图谱"
    return [
        workspace / "local",
        root / ".local",
        sibling_kg / "relore实际试跑/runtime",
        sibling_kg / "HistoryKG-期末工作区/06-新版图谱Agent/.local",
    ]


def _normalize_java_candidate(candidate: Path) -> Path:
    bundle_home = candidate / "Contents/Home"
    if (bundle_home / JAVA_BIN).is_file() and not (candidate / JAVA_BIN).is_file():
        return bundle_home
    return candidate


def validate_java_home(candidate: Path) -> Path | None:
    """Return normalized java_home only if <java_home>/bin/java -version exits 0."""
    try:
        home = _normalize_java_candidate(candidate.expanduser().resolve())
    except OSError:
        return None
    if home == Path("/usr"):
        return None
    java_bin = home / JAVA_BIN
    if not java_bin.is_file():
        return None
    try:
        proc = subprocess.run(
            [str(java_bin), "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return home


def validate_neo4j_home(candidate: Path) -> Path | None:
    """Return resolved neo4j_home if bin/neo4j exists."""
    try:
        home = candidate.expanduser().resolve()
    except OSError:
        return None
    if not (home / NEO4J_BIN).is_file():
        return None
    return home


def _glob_candidates(base: Path, patterns: Sequence[str]) -> list[Path]:
    if not base.is_dir():
        return []
    found: list[Path] = []
    seen: set[Path] = set()
    for pattern in patterns:
        for match in sorted(base.glob(pattern)):
            if match.is_dir() and match not in seen:
                seen.add(match)
                found.append(match)
    return found


def discover_java_home(
    explicit: Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
    root: Path = ROOT,
    allow_system_probe: bool = True,
) -> Path | None:
    """Locate a working JDK/JRE home without trusting the macOS /usr/bin/java stub."""
    environ = env if env is not None else os.environ
    if explicit is not None:
        validated = validate_java_home(explicit)
        if validated is None:
            raise ValueError(f"指定的 JAVA_HOME 不可用（需可执行 bin/java -version）：{explicit}")
        return validated

    if env_java := environ.get("JAVA_HOME", "").strip():
        validated = validate_java_home(Path(env_java))
        if validated is not None:
            return validated

    patterns = ("jdk*", "jre*", "java*", "runtime/jdk*", "runtime/jre*")
    for probe_root in _bounded_probe_roots(root):
        for candidate in _glob_candidates(probe_root, patterns):
            validated = validate_java_home(candidate)
            if validated is not None:
                return validated

    if allow_system_probe:
        java_home_helper = Path("/usr/libexec/java_home")
        if java_home_helper.is_file():
            try:
                proc = subprocess.run(
                    [str(java_home_helper)],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    validated = validate_java_home(Path(proc.stdout.strip()))
                    if validated is not None:
                        return validated
            except (OSError, subprocess.SubprocessError):
                pass
        if which_java := shutil.which("java", path=environ.get("PATH")):
            which_path = Path(which_java)
            if which_path != Path("/usr/bin/java"):
                validated = validate_java_home(which_path.resolve().parent.parent)
                if validated is not None:
                    return validated
    return None


def discover_neo4j_home(
    explicit: Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
    root: Path = ROOT,
    allow_system_probe: bool = True,
) -> Path | None:
    """Locate a Neo4j 5.26+ distribution via CLI, env, or bounded relative paths."""
    environ = env if env is not None else os.environ
    if explicit is not None:
        validated = validate_neo4j_home(explicit)
        if validated is None:
            raise ValueError(f"指定的 NEO4J_HOME 无效（缺少 bin/neo4j）：{explicit}")
        return validated

    if env_neo4j := environ.get("NEO4J_HOME", "").strip():
        validated = validate_neo4j_home(Path(env_neo4j))
        if validated is not None:
            return validated

    patterns = (
        "neo4j-community-5.26*",
        "neo4j*",
        "runtime/neo4j-community-5.26*",
        "runtime/neo4j*",
    )
    for probe_root in _bounded_probe_roots(root):
        for candidate in _glob_candidates(probe_root, patterns):
            validated = validate_neo4j_home(candidate)
            if validated is not None:
                return validated

    if allow_system_probe:
        if which_neo4j := shutil.which("neo4j", path=environ.get("PATH")):
            validated = validate_neo4j_home(Path(which_neo4j).resolve().parent.parent)
            if validated is not None:
                return validated
    return None


def select_bridge_root(preferred: Path | None = None) -> Path:
    """Pick an ASCII writable directory (prefer /tmp/historykg-demo on macOS)."""
    candidates: list[Path] = []
    if preferred is not None:
        candidates.append(preferred)
    else:
        if sys.platform == "darwin":
            candidates.append(Path("/tmp/historykg-demo"))
        candidates.append(Path(tempfile.gettempdir()) / "historykg-demo")
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write-check"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            continue
    return Path(tempfile.gettempdir()) / "historykg-demo"


def _ensure_symlink(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.exists() and link.resolve() == target.resolve():
        return
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        raise RuntimeError(f"目标路径已存在且非软链接：{link}")
    if os.name == "nt":
        # NTFS junctions do not require the Windows symlink privilege.
        import _winapi

        _winapi.CreateJunction(str(target.resolve()), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def render_neo4j_conf(
    *,
    bolt_port: int,
    http_port: int,
    directories: Mapping[str, Path],
) -> str:
    lines = [
        "server.default_listen_address=127.0.0.1",
        "server.bolt.enabled=true",
        f"server.bolt.listen_address=127.0.0.1:{bolt_port}",
        "server.http.enabled=true",
        f"server.http.listen_address=127.0.0.1:{http_port}",
        "server.https.enabled=false",
        "dbms.security.auth_enabled=false",
        "server.memory.heap.initial_size=256m",
        "server.memory.heap.max_size=512m",
        "server.memory.pagecache.size=128m",
    ]
    for sub in RUNTIME_SUBDIRS:
        lines.append(f"server.directories.{sub}={directories[sub].as_posix()}")
    return "\n".join(lines) + "\n"


def prepare_neo4j_runtime(
    neo4j_home: Path,
    java_home: Path,
    neo4j_data: Path,
    *,
    bolt_port: int,
    http_port: int,
    bridge_root: Path | None = None,
) -> dict:
    """Prepare isolated Neo4j conf & ASCII symlinks when any path contains non-ASCII."""
    neo4j_data = neo4j_data.expanduser().resolve()
    for sub in RUNTIME_SUBDIRS:
        (neo4j_data / sub).mkdir(parents=True, exist_ok=True)

    needs_bridge = any(not str(p).isascii() for p in (neo4j_home, java_home, neo4j_data))
    runtime_root = select_bridge_root(bridge_root)
    if bridge_root is None:
        import hashlib

        key = f"{neo4j_home}|{java_home}|{neo4j_data}|{bolt_port}"
        runtime_root /= hashlib.sha256(key.encode()).hexdigest()[:16]

    if needs_bridge:
        eff_neo4j_home = runtime_root / "neo4j-home"
        eff_java_home = runtime_root / "java-home"
        _ensure_symlink(eff_neo4j_home, neo4j_home)
        _ensure_symlink(eff_java_home, java_home)
        eff_dirs = {sub: runtime_root / "neo4j-runtime" / sub for sub in RUNTIME_SUBDIRS}
        for sub, link in eff_dirs.items():
            _ensure_symlink(link, neo4j_data / sub)
    else:
        eff_neo4j_home = neo4j_home
        eff_java_home = java_home
        eff_dirs = {sub: neo4j_data / sub for sub in RUNTIME_SUBDIRS}

    conf_dir = runtime_root / "conf"
    conf_dir.mkdir(parents=True, exist_ok=True)
    source_conf = neo4j_home / "conf"
    for extra_name in ("server-logs.xml", "user-logs.xml", "neo4j-admin.conf"):
        src_file = source_conf / extra_name
        if src_file.is_file():
            shutil.copy2(src_file, conf_dir / extra_name)

    conf_file = conf_dir / "neo4j.conf"
    conf_file.write_text(
        render_neo4j_conf(bolt_port=bolt_port, http_port=http_port, directories=eff_dirs),
        encoding="utf-8",
    )

    env = {
        "NEO4J_HOME": str(eff_neo4j_home),
        "NEO4J_CONF": str(conf_dir),
        "JAVA_HOME": str(eff_java_home),
        "LC_ALL": "en_US.UTF-8",
        "LANG": "en_US.UTF-8",
    }
    return {
        "needs_ascii_bridge": needs_bridge,
        "runtime_root": runtime_root,
        "neo4j_home": eff_neo4j_home,
        "java_home": eff_java_home,
        "conf_dir": conf_dir,
        "conf_file": conf_file,
        "directories": eff_dirs,
        "env": env,
    }


def is_port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_port(host: str, port: int, timeout_s: float = 45.0, interval_s: float = 0.5) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if is_port_open(host, port):
            return True
        time.sleep(interval_s)
    return is_port_open(host, port)


def verify_bolt(port: int) -> None:
    from neo4j import GraphDatabase

    try:
        with GraphDatabase.driver(
            f"bolt://127.0.0.1:{port}", auth=None, connection_timeout=3,
            connection_acquisition_timeout=5, max_transaction_retry_time=0,
        ) as driver:
            driver.verify_connectivity()
    except Exception as exc:
        raise RuntimeError(f"端口 {port} 未通过 Neo4j Bolt 连接检查，请核对实例与端口。") from exc


def stop_neo4j(runtime: Mapping[str, object]) -> None:
    if child := runtime.get("console"):
        # Windows console process belongs to this launcher, never a reused service.
        if child.poll() is None:
            subprocess.run(["taskkill.exe", "/PID", str(child.pid), "/T", "/F"],
                           check=True, capture_output=True, timeout=30)
        return
    neo4j_bin = Path(runtime["neo4j_home"]) / NEO4J_BIN
    run_env = {**os.environ, **dict(runtime["env"])}
    subprocess.run(
        [str(neo4j_bin), "stop"],
        env=run_env,
        cwd=str(runtime["runtime_root"]),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def ensure_neo4j_running(
    *,
    neo4j_home: Path | None,
    java_home: Path | None,
    neo4j_data: Path,
    bolt_port: int,
    http_port: int,
    bridge_root: Path | None = None,
    wait_timeout_s: float = 45.0,
) -> tuple[bool, dict | None]:
    """Start Neo4j only if bolt_port is not already listening; return (started_by_self, runtime)."""
    if is_port_open("127.0.0.1", bolt_port):
        verify_bolt(bolt_port)
        return False, None
    if neo4j_home is None:
        raise RuntimeError(
            "未检测到可用 Neo4j 5.26，请先启动 Neo4j 或通过 --neo4j-home / NEO4J_HOME 指定目录。"
        )
    if java_home is None:
        raise RuntimeError(
            "未检测到可用 JDK 21（已忽略无效 /usr/bin/java 占位桩），"
            "请通过 --java-home / JAVA_HOME 指定有效 JDK 目录。"
        )
    runtime = prepare_neo4j_runtime(
        neo4j_home,
        java_home,
        neo4j_data,
        bolt_port=bolt_port,
        http_port=http_port,
        bridge_root=bridge_root,
    )
    neo4j_bin = Path(runtime["neo4j_home"]) / NEO4J_BIN
    run_env = {**os.environ, **dict(runtime["env"])}
    if neo4j_bin.suffix == ".bat":
        log = runtime["directories"]["logs"] / "console.log"
        with log.open("ab") as out:
            child = subprocess.Popen(
                [str(neo4j_bin), "console"], cwd=str(runtime["runtime_root"]), env=run_env,
                stdout=out, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        runtime["console"] = child
        deadline = time.monotonic() + wait_timeout_s
        try:
            while child.poll() is None and time.monotonic() < deadline:
                if is_port_open("127.0.0.1", bolt_port):
                    verify_bolt(bolt_port)
                    return True, runtime
                time.sleep(0.5)
            raise RuntimeError(f"Neo4j 未能启动，请检查日志：{log}")
        except BaseException:
            stop_neo4j(runtime)
            raise
    proc = subprocess.run(
        [str(neo4j_bin), "start"],
        env=run_env,
        cwd=str(runtime["runtime_root"]),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"Neo4j 启动失败（exit={proc.returncode}）：{detail}")
    if not wait_for_port("127.0.0.1", bolt_port, timeout_s=wait_timeout_s):
        stop_neo4j(runtime)
        raise RuntimeError(
            f"Neo4j 在 {wait_timeout_s:.0f}s 内未监听 127.0.0.1:{bolt_port}，"
            f"请检查日志：{runtime['directories']['logs']}"
        )
    return True, runtime


def resolve_launch_plan(args: argparse.Namespace) -> dict:
    dataset = (args.dataset or _default_dataset()).expanduser().resolve()
    if args.no_extra_datasets:
        extra_datasets: list[Path] = []
    elif args.extra_dataset:
        extra_datasets = [item.expanduser().resolve() for item in args.extra_dataset]
    else:
        default_extra = _default_extra_dataset()
        extra_datasets = [default_extra.resolve()] if default_extra.is_dir() else []

    config_path = (args.config or _default_config()).expanduser().resolve()
    required = [d / "manifest.json" for d in [dataset, *extra_datasets]] + [config_path]
    missing = [str(p) for p in required if not p.is_file()]
    if missing:
        raise ValueError(
            "缺少演示数据或配置文件：" + "、".join(missing)
            + "。请用 --dataset 指定已解压的冻结包。公开仓可运行 python -m tools.verify_public_demo"
        )
    neo4j_data = (args.neo4j_data or _default_neo4j_data()).expanduser().resolve()
    neo4j_home = discover_neo4j_home(args.neo4j_home)
    java_home = discover_java_home(args.java_home)
    bolt_listening = is_port_open("127.0.0.1", args.bolt_port)
    if not bolt_listening and (neo4j_home is None or java_home is None):
        raise ValueError("未找到运行中的 Neo4j，请配置 --neo4j-home 和 --java-home。")
    needs_bridge = any(
        p is not None and not str(p).isascii() for p in (neo4j_home, java_home, neo4j_data)
    )
    serve_cmd = [
        sys.executable,
        "-m",
        "tools.serve_frozen",
        str(dataset),
    ]
    for extra in extra_datasets:
        serve_cmd.extend(["--extra-dataset", str(extra)])
    serve_cmd.extend(["--config", str(config_path), "--port", str(args.port)])
    if args.skip_load:
        serve_cmd.append("--skip-load")

    return {
        "dataset": dataset,
        "extra_datasets": extra_datasets,
        "config": config_path,
        "neo4j_data": neo4j_data,
        "neo4j_home": neo4j_home,
        "java_home": java_home,
        "bolt_port": args.bolt_port,
        "http_port": args.http_port,
        "port": args.port,
        "skip_load": args.skip_load,
        "stop_neo4j_on_exit": args.stop_neo4j_on_exit,
        "bolt_already_listening": bolt_listening,
        "started_by_self_if_launched": not bolt_listening,
        "needs_ascii_bridge": needs_bridge,
        "serve_command": serve_cmd,
    }


def _json_plan(plan: Mapping[str, object]) -> dict:
    return {
        "dataset": str(plan["dataset"]),
        "extra_datasets": [str(p) for p in plan["extra_datasets"]],
        "config": str(plan["config"]),
        "neo4j_data": str(plan["neo4j_data"]),
        "neo4j_home": str(plan["neo4j_home"]) if plan["neo4j_home"] else None,
        "java_home": str(plan["java_home"]) if plan["java_home"] else None,
        "bolt_port": plan["bolt_port"],
        "http_port": plan["http_port"],
        "port": plan["port"],
        "skip_load": plan["skip_load"],
        "stop_neo4j_on_exit": plan["stop_neo4j_on_exit"],
        "bolt_already_listening": plan["bolt_already_listening"],
        "started_by_self_if_launched": plan["started_by_self_if_launched"],
        "needs_ascii_bridge": plan["needs_ascii_bridge"],
        "serve_command": plan["serve_command"],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, help="主冻结数据集目录")
    parser.add_argument(
        "--extra-dataset",
        type=Path,
        action="append",
        help="附加冻结数据集目录（可重复；默认自动探测 ../local/datasets/blinker）",
    )
    parser.add_argument(
        "--no-extra-datasets",
        action="store_true",
        help="仅加载主数据集，不自动加载附加数据集",
    )
    parser.add_argument("--config", type=Path, help="项目配置文件（JSON）")
    parser.add_argument("--neo4j-home", type=Path, help="Neo4j 5.26 安装目录")
    parser.add_argument("--java-home", type=Path, help="JDK/JRE 21 目录")
    parser.add_argument("--neo4j-data", type=Path, help="可写 Neo4j 运行时数据目录")
    parser.add_argument("--bolt-port", type=int, default=7687)
    parser.add_argument("--http-port", type=int, default=7474)
    parser.add_argument("--port", type=int, default=8517)
    parser.add_argument("--skip-load", action="store_true", help="跳过 Neo4j/SQLite 重载")
    parser.add_argument(
        "--stop-neo4j-on-exit",
        action="store_true",
        help="退出时仅停止由本启动器拉起的 Neo4j 实例",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅解析并打印脱敏启动计划")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        plan = resolve_launch_plan(args)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")

    if args.dry_run:
        print(json.dumps(_json_plan(plan), ensure_ascii=False, indent=2))
        return 0

    started_by_self = False
    runtime: dict | None = None
    try:
        started_by_self, runtime = ensure_neo4j_running(
            neo4j_home=plan["neo4j_home"],
            java_home=plan["java_home"],
            neo4j_data=plan["neo4j_data"],
            bolt_port=args.bolt_port,
            http_port=args.http_port,
        )
        serve_env = {
            **os.environ,
            "HISTORYKG_DEMO_BOLT_PORT": str(args.bolt_port),
        }
        proc = subprocess.run(plan["serve_command"], cwd=str(ROOT), env=serve_env, check=False)
        return proc.returncode
    except KeyboardInterrupt:
        return 130
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
    finally:
        if started_by_self and args.stop_neo4j_on_exit and runtime is not None:
            stop_neo4j(runtime)


if __name__ == "__main__":
    raise SystemExit(main())
