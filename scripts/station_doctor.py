#!/usr/bin/env python3
"""Read-only BeeKeeper station preflight. Hardware probes are opt-in and never transmit."""
from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import os
import shutil
import stat
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, asdict
from pathlib import Path
from types import SimpleNamespace


@dataclass
class Check:
    name: str
    status: str
    detail: str


class Report:
    def __init__(self) -> None:
        self.checks: list[Check] = []

    def add(self, name: str, status: str, detail: str) -> None:
        self.checks.append(Check(name, status, detail))

    @property
    def failed(self) -> bool:
        return any(item.status == "FAIL" for item in self.checks)

    def render(self, as_json: bool = False) -> None:
        if as_json:
            print(json.dumps({
                "status": "FAIL" if self.failed else "PASS_WITH_WARNINGS"
                if any(x.status == "WARN" for x in self.checks) else "PASS",
                "checks": [asdict(item) for item in self.checks],
            }, ensure_ascii=False, indent=2))
            return
        for item in self.checks:
            print(f"[{item.status:4}] {item.name}: {item.detail}")
        summary = "FAIL" if self.failed else (
            "PASS WITH WARNINGS" if any(x.status == "WARN" for x in self.checks) else "PASS"
        )
        print(f"\nBeeKeeper station preflight: {summary}")


def _version(command: str) -> tuple[int, ...] | None:
    executable = shutil.which(command)
    if not executable:
        return None
    try:
        result = subprocess.run(
            [executable, "--version"], capture_output=True, text=True,
            timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (result.stdout or result.stderr).strip()
    import re
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    if result.returncode != 0 or not match:
        return None
    return tuple(int(part or 0) for part in match.groups())


def _is_loopback_url(value: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        # Only literal IPs are accepted: DNS names can be rebound between
        # validation and connection. The station services bind to loopback.
        return ipaddress.ip_address(parsed.hostname).is_loopback
    except (ValueError, TypeError):
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never let a loopback diagnostic request escape to another host.
        return None


def _request(url: str, headers: dict[str, str] | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers=headers or {}, method="GET")
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=4) as response:
            data = response.read(65537)
            if len(data) > 65536:
                raise ValueError("response exceeds 64 KiB preflight limit")
            return int(response.status), data
    except urllib.error.HTTPError as exc:
        body = exc.read(65537)
        return int(exc.code), body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ConnectionError(type(exc).__name__) from None


def _append_path(base: str, suffix: str) -> str:
    return base.rstrip("/") + suffix


def check_repositories(report: Report, root: Path, monitor: Path | None) -> None:
    required = (
        "network/source_api.py",
        "monitor-bridge/bridge.mjs",
        "camera/runtime.py",
        "camera/model_manifest.py",
        "network/meshcore/hardware_probe.py",
        "scripts/install-linux.sh",
        "scripts/Start-BeeKeeperStation.ps1",
    )
    missing = [name for name in required if not (root / name).is_file()]
    report.add(
        "BeeKeeper3000 repository",
        "FAIL" if missing else "PASS",
        "missing: " + ", ".join(missing) if missing else "required station modules and launchers are present",
    )
    if monitor is None:
        report.add("Beekeeper-Monitor repository", "WARN", "checkout not found; pass --monitor-repo to verify it")
        return
    monitor_required = (
        "integrations/local_ingest.py",
        "integrations/event_contracts.py",
        "integrations/event_store.py",
        "integrations/store_backup.py",
    )
    missing = [name for name in monitor_required if not (monitor / name).is_file()]
    report.add(
        "Beekeeper-Monitor repository",
        "FAIL" if missing else "PASS",
        "missing: " + ", ".join(missing) if missing else "receiver, strict event contract, storage and backup modules are present",
    )


def check_versions(report: Report) -> None:
    py = sys.version_info
    report.add(
        "Python runtime",
        "PASS" if py.major == 3 and py.minor >= 11 else "FAIL",
        f"Python {py.major}.{py.minor}.{py.micro}" + ("" if py.minor >= 11 else "; version 3.11+ required"),
    )
    node = _version("node")
    if node is None:
        report.add("Node.js runtime", "FAIL", "Node.js 20+ is required for the bridge; executable not found or version unreadable")
    else:
        report.add("Node.js runtime", "PASS" if node[0] >= 20 else "FAIL",
                   f"Node.js {'.'.join(map(str, node))}" + ("" if node[0] >= 20 else "; version 20+ required"))


def check_bridge_config(report: Report) -> None:
    require_cursor = os.environ.get("BRIDGE_REQUIRE_CURSOR", "").strip().lower()
    if require_cursor == "true":
        report.add("Bridge cursor safety", "PASS", "BRIDGE_REQUIRE_CURSOR=true")
    elif require_cursor == "false":
        report.add("Bridge cursor safety", "FAIL", "lossy latest-only compatibility mode is disabled for operational use")
    else:
        report.add("Bridge cursor safety", "WARN", "BRIDGE_REQUIRE_CURSOR is not visible in this shell; deployment must set it to true")
    state_file = os.environ.get("BRIDGE_STATE_FILE", "").strip()
    if state_file:
        path = Path(state_file).expanduser()
        if path.exists() and path.is_dir():
            report.add("Bridge checkpoint path", "FAIL", "configured checkpoint path is a directory")
        else:
            parent = path.parent
            report.add("Bridge checkpoint path", "PASS" if parent.exists() else "WARN",
                       "configured path is present" if parent.exists() else "parent directory does not exist yet")
    else:
        report.add("Bridge checkpoint path", "WARN", "BRIDGE_STATE_FILE is not visible in this shell; verify persistent protected storage")


def _sqlite_sidecar_issue(candidate: Path, *, database_missing: bool = False) -> tuple[str | None, bool]:
    """Inspect existing SQLite sidecars without opening or creating any file."""
    group_access = False
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = Path(str(candidate) + suffix)
        try:
            metadata = sidecar.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return "SQLite sidecar metadata could not be inspected", False
        if database_missing:
            return "SQLite sidecar exists without its database", False
        is_reparse = bool(getattr(metadata, "st_file_attributes", 0) & 0x400)
        if stat.S_ISLNK(metadata.st_mode) or is_reparse:
            return "SQLite sidecar is a symbolic link or reparse point", False
        if not stat.S_ISREG(metadata.st_mode):
            return "SQLite sidecar is not a regular file", False
        if int(getattr(metadata, "st_nlink", 1)) != 1:
            return "SQLite sidecar has multiple hard links", False
        if os.name == "posix":
            mode = stat.S_IMODE(metadata.st_mode)
            if mode & 0o007:
                return "SQLite sidecar grants permissions to other users", False
            if mode & 0o070:
                group_access = True
    return None, group_access


def _storage_target_status(raw_path: str, *, sqlite: bool = False) -> tuple[str, str]:
    """Inspect storage-path metadata only; never open, create, chmod or resolve it."""
    try:
        candidate = Path(raw_path).expanduser()
    except (OSError, RuntimeError, TypeError, ValueError):
        return "FAIL", "configured storage path is invalid"

    if any(part == ".." for part in candidate.parts):
        return "FAIL", "parent traversal is not permitted"
    if not candidate.is_absolute():
        return "WARN", "relative path is working-directory dependent; no metadata inspected"
    parts = candidate.parts
    if len(parts) < 3:
        return "FAIL", "storage target must be inside a dedicated data directory"

    current = Path(parts[0])
    group_access = False
    windows_acl_unchecked = os.name != "posix"
    for index, part in enumerate(parts[1:]):
        current = current / part
        is_target = index == len(parts[1:]) - 1
        try:
            metadata = current.lstat()
        except FileNotFoundError:
            if is_target:
                if sqlite:
                    issue, sidecar_group_access = _sqlite_sidecar_issue(candidate, database_missing=True)
                    if issue:
                        return "FAIL", issue
                    group_access = group_access or sidecar_group_access
                if windows_acl_unchecked:
                    return "WARN", "target is absent; path metadata checked, Windows ACLs need separate review"
                if group_access:
                    return "WARN", "target is absent; existing group-accessible sidecars need service-account review"
                return "WARN", "target is not present; no file was created or opened"
            return "WARN", "a parent directory is not present; no directory was created"
        except OSError:
            return "FAIL", "filesystem metadata could not be inspected"

        is_reparse = bool(getattr(metadata, "st_file_attributes", 0) & 0x400)
        if stat.S_ISLNK(metadata.st_mode) or is_reparse:
            return "FAIL", "symbolic links and reparse points are not permitted"

        if is_target:
            if not stat.S_ISREG(metadata.st_mode):
                return "FAIL", "storage target is not a regular file"
            if int(getattr(metadata, "st_nlink", 1)) != 1:
                return "FAIL", "storage target has multiple hard links"
            if os.name == "posix":
                mode = stat.S_IMODE(metadata.st_mode)
                if mode & 0o007:
                    return "FAIL", "storage file grants permissions to other users"
                if mode & 0o070:
                    group_access = True
            if sqlite:
                issue, sidecar_group_access = _sqlite_sidecar_issue(candidate)
                if issue:
                    return "FAIL", issue
                group_access = group_access or sidecar_group_access
            break

        if not stat.S_ISDIR(metadata.st_mode):
            return "FAIL", "a storage parent component is not a directory"
        if os.name == "posix":
            mode = stat.S_IMODE(metadata.st_mode)
            if mode & stat.S_IWOTH and not mode & stat.S_ISVTX:
                return "FAIL", "a storage parent is world-writable without a sticky bit"
            if index == len(parts[1:]) - 2:
                if mode & 0o007:
                    return "FAIL", "the storage directory grants access to other users"
                if mode & 0o070:
                    group_access = True
            elif mode & stat.S_IWGRP:
                group_access = True

    if windows_acl_unchecked:
        return "WARN", "path, reparse-point and link-count metadata checked; Windows ACLs need separate review"
    if group_access:
        return "WARN", "path metadata is valid; group access must be checked against the service account"
    return "PASS", "path metadata and private POSIX permission checks passed"


def check_storage_paths(report: Report, environ=None) -> None:
    """Check configured station storage paths without reading file contents."""
    env = os.environ if environ is None else environ
    configured = (
        ("HORNET3000_EVENT_DB", True),
        ("VESPAGUARD_INGEST_DB", True),
        ("BEEKEEPER_CAMERA_OUTBOX", True),
        ("BRIDGE_STATE_FILE", False),
    )
    for variable, sqlite in configured:
        raw_path = str(env.get(variable, "")).strip()
        name = "Station storage " + variable
        if not raw_path:
            report.add(name, "WARN", "not configured in this process; path was not inspected")
            continue
        status, detail = _storage_target_status(raw_path, sqlite=sqlite)
        report.add(name, status, detail)


def check_services(report: Report, source_url: str, monitor_ingest_url: str) -> None:
    source_key = os.environ.get("HORNET3000_API_KEY", "")
    monitor_token = os.environ.get("BEEKEEPER_MONITOR_INGEST_TOKEN") or os.environ.get("VESPAGUARD_INGEST_TOKEN", "")
    source_base = source_url.rstrip("/")
    monitor_base = monitor_ingest_url.removesuffix("/api/v1/events").rstrip("/")
    for name, url in (("Source API", source_base + "/api/events?limit=1&cursor=start"),
                      ("Monitor receiver", monitor_base + "/api/v1/events?limit=1")):
        if not _is_loopback_url(url):
            report.add(name + " endpoint", "FAIL", "only HTTP(S) loopback endpoints are permitted by this preflight")
            continue
        headers: dict[str, str] = {}
        if name == "Source API" and source_key:
            headers["X-API-Key"] = source_key
        if name == "Monitor receiver" and monitor_token:
            headers["Authorization"] = "Bearer " + monitor_token
        try:
            status, body = _request(url, headers)
            if status == 200:
                try:
                    payload = json.loads(body.decode("utf-8"))
                except (UnicodeError, json.JSONDecodeError):
                    payload = None
                if name == "Source API":
                    valid = isinstance(payload, dict) and isinstance(payload.get("events"), list) and isinstance(payload.get("next_cursor"), str)
                else:
                    valid = isinstance(payload, dict) and isinstance(payload.get("events"), list)
                report.add(name + " authenticated read", "PASS" if valid else "FAIL",
                           "authenticated read-only endpoint returned the expected bounded JSON contract" if valid
                           else "HTTP 200 but response did not match the expected JSON contract")
            elif status == 401 and not (source_key if name == "Source API" else monitor_token):
                report.add(name + " authenticated read", "WARN", "service is reachable, but its token is not available in this shell; authentication was not verified")
            else:
                report.add(name + " authenticated read", "FAIL", f"service returned HTTP {status}")
        except ConnectionError as exc:
            report.add(name + " authenticated read", "FAIL", f"loopback service unavailable ({exc}); check process/service and local firewall")


def check_model(report: Report, root: Path, manifest_arg: str | None, *, no_model: bool = False) -> None:
    if no_model:
        report.add(
            "Camera model manifest",
            "WARN",
            "disabled by --no-model; manifest is ignored and no model file is read or executed",
        )
        return
    manifest_value = manifest_arg or os.environ.get("BEEKEEPER_MODEL_MANIFEST", "").strip()
    if not manifest_value:
        report.add("Camera model manifest", "WARN", "no model configured; camera AI remains disabled")
        return
    try:
        sys.path.insert(0, str(root))
        from camera.model_manifest import load_manifest
        manifest = load_manifest(manifest_value, verify_model=True)
        report.add("Camera model manifest", "PASS",
                   "model file hash, path confinement, source metadata and license-review gate passed")
        try:
            import onnxruntime
            available = "CPUExecutionProvider" in onnxruntime.get_available_providers()
            report.add("ONNX Runtime CPU", "PASS" if available else "FAIL",
                       "CPUExecutionProvider available" if available else "CPUExecutionProvider missing")
        except ImportError:
            report.add("ONNX Runtime CPU", "FAIL", "onnxruntime is not installed in this Python environment")
            return
        if not available:
            return
        try:
            import numpy as np
            from camera.onnx_detector import OnnxDetector
            detector = OnnxDetector(manifest, intra_op_threads=2)
            detector.detect(np.zeros((manifest.height, manifest.width, 3), dtype=np.uint8))
            report.add(
                "ONNX CPU inference smoke test",
                "PASS",
                f"synthetic {manifest.width}x{manifest.height} frame processed; outputs discarded locally",
            )
        except Exception as exc:
            report.add(
                "ONNX CPU inference smoke test",
                "FAIL",
                f"synthetic inference failed ({type(exc).__name__}); frame and model outputs were not printed or sent",
            )
    except Exception as exc:
        report.add("Camera model manifest", "FAIL", f"model manifest validation failed ({type(exc).__name__}); details omitted to avoid leaking local paths")


def check_camera(report: Report, source: str | None) -> None:
    if not source:
        report.add("Live camera test", "WARN", "skipped; pass --test-camera and --camera-source to open the configured source and read one frame")
        return
    try:
        import cv2
        from camera.runtime import _capture_source
        capture = _capture_source(source)
        try:
            if not capture.isOpened():
                raise RuntimeError("camera did not open")
            ok, frame = capture.read()
            if not ok or frame is None or not hasattr(frame, "shape"):
                raise RuntimeError("camera returned no frame")
            report.add("Live camera test", "PASS", f"camera opened and returned one frame ({frame.shape[1]}x{frame.shape[0]}); frame not saved")
        finally:
            capture.release()
    except Exception as exc:
        report.add("Live camera test", "FAIL", f"camera could not be verified ({type(exc).__name__}); source URL and credentials are not printed")


def check_radio(report: Report, port: str | None, station_id: str | None, signing_key: str | None) -> None:
    if not port:
        report.add("MeshCore hardware test", "WARN", "skipped; pass --probe-radio, --radio-port, --station-id and --signing-key for connect-only test")
        return
    if not station_id or not signing_key:
        report.add("MeshCore hardware test", "FAIL", "station ID and private key path are required for a connect-only probe")
        return
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from network.meshcore.hardware_probe import run_probe
        args = SimpleNamespace(
            port=port, station_id=station_id, signing_key=signing_key,
            channel=0, data_type=0xB301, baudrate=115200,
            probe=True, transmit_test_packet=False,
        )
        result = asyncio.run(run_probe(args))
        if result.get("serial_connected") is True and result.get("transmitted") is False:
            report.add("MeshCore hardware test", "PASS", "radio serial connected and closed; no packet transmitted")
        else:
            report.add("MeshCore hardware test", "FAIL", "radio probe did not confirm a connect-only result")
    except Exception as exc:
        report.add("MeshCore hardware test", "FAIL", f"connect-only probe failed ({type(exc).__name__}); key and port details omitted")


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description="Read-only BeeKeeper3000 station checks. No data is written or transmitted."
    )
    parser.add_argument("--monitor-repo", default=os.environ.get("BEEKEEPER_MONITOR_REPO", ""))
    parser.add_argument("--source-url", default=os.environ.get("HORNET3000_URL", "http://127.0.0.1:8787"))
    parser.add_argument("--monitor-ingest-url", default=os.environ.get("BEEKEEPER_MONITOR_INGEST_URL", "http://127.0.0.1:8765/api/v1/events"))
    parser.add_argument("--model-manifest", default=None)
    parser.add_argument(
        "--no-model",
        action="store_true",
        help="Force model checks off; ignore manifest arguments/environment and never load or execute a model",
    )
    parser.add_argument("--test-camera", action="store_true", help="Explicitly open the configured camera and read one frame")
    parser.add_argument("--camera-source", default=None, help="Camera index, local file or RTSP(S)/HTTP(S) source; never printed")
    parser.add_argument("--probe-radio", action="store_true", help="Explicitly connect to MeshCore; sends no packet")
    parser.add_argument("--radio-port", default=None)
    parser.add_argument("--station-id", default=os.environ.get("HORNET3000_STATION_ID", None))
    parser.add_argument("--signing-key", default=None, help="Path to a private Ed25519 test key; never printed")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON report")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    monitor_value = args.monitor_repo.strip()
    if not monitor_value:
        sibling = root.parent / "Beekeeper-Monitor"
        monitor = sibling.resolve() if (sibling / "integrations" / "local_ingest.py").is_file() else None
    else:
        try:
            monitor = Path(monitor_value).expanduser().resolve(strict=True)
        except OSError:
            monitor = None
    report = Report()
    check_repositories(report, root, monitor)
    check_versions(report)
    check_bridge_config(report)
    check_storage_paths(report)
    check_services(report, args.source_url, args.monitor_ingest_url)
    check_model(report, root, args.model_manifest, no_model=args.no_model)
    if args.test_camera:
        if not args.camera_source and not os.environ.get("BEEKEEPER_CAMERA_SOURCE"):
            report.add("Live camera test", "FAIL", "--test-camera requires --camera-source or BEEKEEPER_CAMERA_SOURCE")
        else:
            check_camera(report, args.camera_source or os.environ.get("BEEKEEPER_CAMERA_SOURCE"))
    else:
        report.add("Live camera test", "WARN", "skipped; --test-camera is required to access a camera")
    if args.probe_radio:
        check_radio(report, args.radio_port, args.station_id, args.signing_key)
    else:
        report.add("MeshCore hardware test", "WARN", "skipped; radio access is opt-in and no packet is ever transmitted")
    report.render(args.json)
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
