"""HarmonyOS / OpenHarmony device discovery, USB->Wireless HDC auto-setup, and info reader."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any


APP_DIR = Path.home() / "Library" / "Application Support" / "Mirrordeck"
WIRELESS_MAP_FILE = APP_DIR / "harmony_wireless.json"
TMODE_ATTEMPTS_FILE = APP_DIR / "harmony_tmode_attempts.json"
SERVER_RESTART_FILE = APP_DIR / "harmony_server_restart"
DEVICE_SERIAL_MARKER = "/data/local/tmp/.mirrordeck_serial"
HDC_WIRELESS_PORT = 8710
SERVER_RESTART_COOLDOWN = 60.0
TMODE_LOOP_GUARD_SECONDS = 120.0
TMODE_RETRY_SECONDS = 1800.0
PRIVATE_WIFI_NETWORKS = tuple(
    ipaddress.IPv4Network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
)


def _clean_output(text: str) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def _valid_param(value: str) -> str:
    cleaned = _clean_output(value)
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if "fail!" in lowered or "errnum" in lowered or "[fail]" in lowered:
        return ""
    return cleaned


def find_hdc() -> str | None:
    env_hdc = os.environ.get("HDC_BIN", "").strip()
    if env_hdc and os.access(env_hdc, os.X_OK):
        return env_hdc

    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "Tools" / "hdc",
        here / "Tools" / "hdc",
        Path("/opt/homebrew/bin/hdc"),
        Path("/usr/local/bin/hdc"),
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    found = shutil.which("hdc")
    return found if found and os.access(found, os.X_OK) else None


def _hdc_env(hdc_path: str) -> dict[str, str]:
    env = dict(os.environ)
    hdc_dir = str(Path(hdc_path).resolve().parent)
    for key in ("DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"):
        existing = env.get(key, "")
        env[key] = f"{hdc_dir}:{existing}" if existing else hdc_dir
    return env


def _run_hdc(hdc_path: str, args: list[str], timeout: float = 5.0) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            [hdc_path, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_hdc_env(hdc_path),
        )
        output = _clean_output((completed.stdout or "") + ("\n" + completed.stderr if completed.stderr else ""))
        return completed.returncode, output
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def _format_gib(kb: int) -> str:
    gb = kb / (1024.0 * 1024.0)
    if gb >= 1024:
        return f"{gb / 1024.0:.2f} TB"
    if gb >= 1.0:
        return f"{gb:.1f} GB"
    return f"{kb / 1024.0:.0f} MB"


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_json(path: Path, data: dict[str, Any]) -> None:
    tmp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except OSError:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def _valid_lan_ip(ip_text: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip_text.strip())
    except ValueError:
        return False
    if addr.is_loopback or addr.is_link_local or addr.is_unspecified:
        return False
    return any(addr in net for net in PRIVATE_WIFI_NETWORKS)


def _port_open(endpoint: str, timeout: float = 0.45) -> bool:
    if ":" not in endpoint:
        return False
    host, port_str = endpoint.rsplit(":", 1)
    if not port_str.isdigit():
        return False
    try:
        with socket.create_connection((host, int(port_str)), timeout=timeout):
            return True
    except OSError:
        return False


def _active_harmony_work(serial: str | None = None, hdc_path: str | None = None) -> bool:
    try:
        proc = subprocess.run(
            ["/bin/ps", "-axww", "-o", "command="],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=3.0,
        )
        lines = proc.stdout.splitlines()
    except Exception:
        lines = []

    for line in lines:
        if "hdc" not in line:
            continue
        if serial and serial not in line:
            continue
        if re.search(r"\b(?:install|file\s+send|fport)\b", line):
            return True

    if hdc_path:
        fport_args = ["-t", serial, "fport", "ls"] if serial else ["fport", "ls"]
        code, out = _run_hdc(hdc_path, fport_args, timeout=2.0)
        if code == 0 and any(tok in out for tok in ("scrcpy_grpc_socket", "uitest_socket")):
            return True
    return False


def _can_restart_hdc_server(hdc_path: str | None = None) -> bool:
    if _active_harmony_work(hdc_path=hdc_path):
        return False
    try:
        last = float(SERVER_RESTART_FILE.read_text(encoding="utf-8").strip())
        if time.time() - last < SERVER_RESTART_COOLDOWN:
            return False
    except Exception:
        pass
    return True


def _restart_hdc_server(hdc_path: str) -> bool:
    if not _can_restart_hdc_server(hdc_path):
        return False
    try:
        SERVER_RESTART_FILE.parent.mkdir(parents=True, exist_ok=True)
        SERVER_RESTART_FILE.write_text(f"{time.time():.3f}\n", encoding="utf-8")
    except OSError:
        pass
    _run_hdc(hdc_path, ["start", "-r"], timeout=6.0)
    time.sleep(0.6)
    return True


def _tmode_decision(last: dict[str, Any] | None, now: float, forced: bool) -> str:
    if not last:
        return "try"
    elapsed = now - float(last.get("at", 0.0) or 0.0)
    if elapsed < TMODE_LOOP_GUARD_SECONDS:
        return "loop_guard"
    if not forced and not last.get("ok") and elapsed < TMODE_RETRY_SECONDS:
        return "backoff"
    return "try"


def _parse_targets_detailed(
    output: str,
) -> tuple[list[tuple[str, str]], list[dict[str, str]], set[str]]:
    """Return (connected_targets[(endpoint, transport_kind)], usb_issues, stale_tcp_endpoints)."""
    connected: list[tuple[str, str]] = []
    issues: list[dict[str, str]] = []
    stale_tcp: set[str] = set()
    text = _clean_output(output)
    if not text or "[empty]" in text.lower() or "connect server failed" in text.lower():
        return connected, issues, stale_tcp

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("["):
            continue
        parts = line.split()
        endpoint = parts[0]
        if not re.match(r"^[\w.:-]+$", endpoint):
            continue
        if len(parts) == 1:
            kind = "无线" if ":" in endpoint else "USB"
            connected.append((endpoint, kind))
            continue
        transport_raw = parts[1].upper() if len(parts) >= 2 else ""
        state_raw = parts[2].lower() if len(parts) >= 3 else "connected"
        kind = "无线" if (transport_raw == "TCP" or ":" in endpoint) else "USB"
        if state_raw == "connected":
            connected.append((endpoint, kind))
        elif kind == "USB":
            issue_state = "unauthorized" if "unauth" in state_raw else "offline"
            issues.append({"serial": endpoint, "state": issue_state, "kind": "HarmonyOS USB"})
        else:
            stale_tcp.add(endpoint)
    return connected, issues, stale_tcp


def _parse_targets(output: str) -> tuple[list[tuple[str, str]], list[dict[str, str]]]:
    connected, issues, _stale = _parse_targets_detailed(output)
    return connected, issues


def _extract_wlan_ip(text: str) -> str:
    for m in re.finditer(r"\binet\s+(?:addr:)?(\d+\.\d+\.\d+\.\d+)\b", text or ""):
        candidate = m.group(1)
        if _valid_lan_ip(candidate):
            return candidate
    return ""


def _probe_device(
    hdc_path: str,
    endpoint: str,
    kind: str,
    wireless_map: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    write_marker = ""
    if kind == "USB" and re.fullmatch(r"[\w-]+", endpoint):
        write_marker = (
            f"if [ \"$(cat {DEVICE_SERIAL_MARKER} 2>/dev/null)\" != '{endpoint}' ]; then "
            f"printf '%s' '{endpoint}' > {DEVICE_SERIAL_MARKER} 2>/dev/null; fi; "
        )
    script = (
        write_marker
        + "echo S=$(param get const.serial 2>/dev/null); "
        + f"echo P=$(cat {DEVICE_SERIAL_MARKER} 2>/dev/null); "
        + "echo M=$(param get const.product.manufacturer 2>/dev/null); "
        + "echo D=$(param get const.product.model 2>/dev/null); "
        + "echo N=$(param get const.product.name 2>/dev/null); "
        + "echo K=$(param get const.product.marketname 2>/dev/null); "
        + "echo T=$(param get const.product.devicetype 2>/dev/null); "
        + ("echo __WLAN__; ifconfig wlan0 2>/dev/null" if kind == "USB" else "")
    )
    code, out = _run_hdc(hdc_path, ["-t", endpoint, "shell", script], timeout=4.5)
    if code != 0 and not out:
        return None
    if "[fail]" in out.lower() and "=" not in out:
        return None

    kv: dict[str, str] = {}
    wlan_lines: list[str] = []
    in_wlan = False
    for line in out.splitlines():
        stripped = line.strip()
        if stripped == "__WLAN__":
            in_wlan = True
            continue
        if in_wlan:
            wlan_lines.append(stripped)
        elif "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = _valid_param(v)

    marker_serial = kv.get("P", "").strip()
    if marker_serial and not re.fullmatch(r"[\w-]+", marker_serial):
        marker_serial = ""

    mapped_serial = (wireless_map or {}).get(endpoint, "").strip()
    verified_serial = kv.get("S") or (endpoint if kind == "USB" else "") or marker_serial
    # Never trust a cached IP->serial mapping when the wireless device reports a
    # different hardware serial or marker (e.g. DHCP reassigned the IP to another phone).
    if kind == "无线":
        if verified_serial:
            serial = verified_serial
        else:
            serial = endpoint
    else:
        serial = verified_serial or mapped_serial or endpoint
    if not serial:
        return None

    manufacturer = kv.get("M") or "HUAWEI"
    model = kv.get("D") or endpoint
    market = kv.get("K") or kv.get("N") or model
    dev_type = (kv.get("T") or "").lower()
    device_class = "tablet" if "tablet" in dev_type or "pad" in dev_type else "phone"
    transport = {
        "endpoint": endpoint,
        "type": kind,
        "label": "USB" if kind == "USB" else "无线 HDC",
        "state": "已连接",
    }
    return {
        "identity": serial,
        "platform": "harmony",
        "manufacturer": manufacturer,
        "model": model,
        "market_name": market,
        "tv": "tv" in dev_type,
        "emulator": "emulator" in dev_type,
        "device_class": device_class,
        "transports": [transport],
        "wireless": kind == "无线",
        "_wlan_ip": _extract_wlan_ip("\n".join(wlan_lines)) if kind == "USB" else "",
    }


def _connect_wireless_endpoint(
    hdc_path: str,
    endpoint: str,
    stale_tcp: set[str],
    allow_server_restart: bool = True,
) -> bool:
    if endpoint in stale_tcp:
        _run_hdc(hdc_path, ["tconn", endpoint, "-remove"], timeout=3.0)
        stale_tcp.discard(endpoint)
    _code, out = _run_hdc(hdc_path, ["tconn", endpoint], timeout=4.0)
    if "connect ok" in out.lower() or "already connected" in out.lower():
        return True
    if allow_server_restart and _port_open(endpoint, 0.5) and _restart_hdc_server(hdc_path):
        _code2, out2 = _run_hdc(hdc_path, ["tconn", endpoint], timeout=4.0)
        return "connect ok" in out2.lower() or "already connected" in out2.lower()
    return False


def scan(
    usb_check: bool = False,
    fresh_server: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Return connected HarmonyOS devices (auto-enabling & merging USB + wireless HDC) and USB issues."""
    hdc = find_hdc()
    if not hdc:
        return [], []

    if fresh_server:
        _restart_hdc_server(hdc)

    code, out = _run_hdc(hdc, ["list", "targets", "-v"], timeout=5.0)
    if code != 0 and not out:
        return [], []
    if "version is too low" in out.lower() and _restart_hdc_server(hdc):
        code, out = _run_hdc(hdc, ["list", "targets", "-v"], timeout=5.0)

    targets, issues, stale_tcp = _parse_targets_detailed(out)
    # Always probe USB targets BEFORE wireless targets so the device marker and
    # wireless_map[ip:port -> usb_serial] are populated before probing wireless!
    targets.sort(key=lambda item: 0 if item[1] == "USB" else 1)
    wireless_map: dict[str, str] = {
        str(k): str(v)
        for k, v in _load_json(WIRELESS_MAP_FILE).items()
        if isinstance(k, str) and isinstance(v, str) and ":" in k and v
    }
    original_wireless_map = dict(wireless_map)
    tmode_attempts = _load_json(TMODE_ATTEMPTS_FILE)
    tmode_changed = False

    connected_tcp = {ep for ep, kind in targets if kind == "无线"}
    probed_cache: dict[tuple[str, str], dict[str, Any]] = {}
    need_rescan = False

    # 1. Probe connected targets & auto-enable Wireless HDC (`tmode port 8710`) for USB phones
    for endpoint, kind in targets:
        info_obj = _probe_device(hdc, endpoint, kind, wireless_map)
        if not info_obj:
            continue
        probed_cache[(endpoint, kind)] = info_obj
        if kind != "USB":
            continue

        ident = info_obj["identity"]
        wlan_ip = info_obj.get("_wlan_ip", "")
        if not wlan_ip:
            continue
        wireless_ep = f"{wlan_ip}:{HDC_WIRELESS_PORT}"
        wireless_map[wireless_ep] = ident
        if wireless_ep in connected_tcp:
            continue

        port_ready = _port_open(wireless_ep, 0.45)
        if not port_ready:
            if _active_harmony_work(endpoint):
                continue
            decision = _tmode_decision(tmode_attempts.get(ident), time.time(), forced=usb_check)
            if decision != "try":
                continue
            _tcode, tout = _run_hdc(hdc, ["-t", endpoint, "tmode", "port", str(HDC_WIRELESS_PORT)], timeout=6.0)
            opened = False
            if "successful" in tout.lower() or _port_open(wireless_ep, 0.45):
                for _ in range(10):
                    if _port_open(wireless_ep, 0.4):
                        opened = True
                        break
                    time.sleep(0.25)
            tmode_attempts[ident] = {"at": time.time(), "ok": opened}
            tmode_changed = True
            port_ready = opened

        if port_ready and _connect_wireless_endpoint(hdc, wireless_ep, stale_tcp):
            connected_tcp.add(wireless_ep)
            need_rescan = True

    # 2. Auto-reconnect previously paired wireless HarmonyOS endpoints when USB is unplugged
    candidate_wireless = set(wireless_map.keys()) | stale_tcp
    for wireless_ep in sorted(candidate_wireless):
        if wireless_ep in connected_tcp:
            continue
        if _port_open(wireless_ep, 0.45) and _connect_wireless_endpoint(hdc, wireless_ep, stale_tcp):
            connected_tcp.add(wireless_ep)
            need_rescan = True

    if tmode_changed:
        _save_json(TMODE_ATTEMPTS_FILE, tmode_attempts)
    if wireless_map != original_wireless_map:
        _save_json(WIRELESS_MAP_FILE, wireless_map)

    if need_rescan:
        # Give USB/TCP daemon 0.3s to settle if `tmode port` just ran
        time.sleep(0.3)
        code2, out2 = _run_hdc(hdc, ["list", "targets", "-v"], timeout=5.0)
        if code2 == 0 or out2:
            targets, issues, _ = _parse_targets_detailed(out2)
            targets.sort(key=lambda item: 0 if item[1] == "USB" else 1)

    merged: dict[str, dict[str, Any]] = {}
    wireless_map_dirty = False
    for endpoint, kind in targets:
        info_obj = probed_cache.get((endpoint, kind)) or _probe_device(hdc, endpoint, kind, wireless_map)
        if not info_obj:
            continue
        cleaned_info = {k: v for k, v in info_obj.items() if not k.startswith("_")}
        ident = cleaned_info["identity"]
        if kind == "无线" and ident != endpoint and wireless_map.get(endpoint) != ident:
            wireless_map[endpoint] = ident
            wireless_map_dirty = True
        if ident in merged:
            existing = merged[ident]
            if not any(t["endpoint"] == endpoint for t in existing["transports"]):
                existing["transports"].append(cleaned_info["transports"][0])
                existing["transports"].sort(key=lambda t: 0 if t["type"] == "USB" else 1)
            existing["wireless"] = any(t["type"] == "无线" for t in existing["transports"])
        else:
            merged[ident] = cleaned_info
    if wireless_map_dirty:
        _save_json(WIRELESS_MAP_FILE, wireless_map)

    devices = sorted(merged.values(), key=lambda d: (d["model"].lower(), d["identity"]))
    return devices, issues


def forget(endpoint: str) -> bool:
    """Forget a saved wireless HarmonyOS endpoint and disconnect it if present."""
    ep = (endpoint or "").strip()
    if not ep or ":" not in ep:
        return False
    wireless_map = _load_json(WIRELESS_MAP_FILE)
    removed = wireless_map.pop(ep, None) is not None
    if removed:
        _save_json(WIRELESS_MAP_FILE, wireless_map)
    hdc = find_hdc()
    if hdc:
        _run_hdc(hdc, ["tconn", ep, "-remove"], timeout=4.0)
    return removed


def info(serial: str) -> list[dict[str, Any]]:
    """Read structured device info sections for a HarmonyOS device."""
    hdc = find_hdc()
    if not hdc:
        raise RuntimeError("未找到 HDC 工具，无法读取鸿蒙设备信息")
    if not serial or not re.match(r"^[\w.:-]+$", serial):
        raise ValueError("无效的鸿蒙设备标识")

    script = (
        "echo __KV__; "
        "echo serial=$(param get const.serial 2>/dev/null); "
        f"echo marker=$(cat {DEVICE_SERIAL_MARKER} 2>/dev/null); "
        "echo brand=$(param get const.product.manufacturer 2>/dev/null); "
        "echo model=$(param get const.product.model 2>/dev/null); "
        "echo name=$(param get const.product.name 2>/dev/null); "
        "echo market=$(param get const.product.marketname 2>/dev/null); "
        "echo os_full=$(param get const.ohos.fullname 2>/dev/null); "
        "echo sw_ver=$(param get const.product.software.version 2>/dev/null); "
        "echo api_ver=$(param get const.ohos.apiversion 2>/dev/null); "
        "echo abi=$(param get const.product.cpu.abilist 2>/dev/null); "
        "echo arch=$(uname -m 2>/dev/null); "
        "echo __BAT__; "
        "hidumper -s BatteryService -a '-i' 2>/dev/null; "
        "echo __MEM__; "
        "cat /proc/meminfo 2>/dev/null; "
        "echo __DISK__; "
        "df -k /data 2>/dev/null; "
        "echo __DISP__; "
        "hidumper -s DisplayManagerService -a '-a' 2>/dev/null; "
        "echo __NET__; "
        "ifconfig 2>/dev/null"
    )
    code, out = _run_hdc(hdc, ["-t", serial, "shell", script], timeout=7.0)
    if code != 0 and not out:
        raise RuntimeError("无法连接鸿蒙设备读取信息")

    section_mode = ""
    kv: dict[str, str] = {}
    bat: dict[str, str] = {}
    mem: dict[str, int] = {}
    disk_line = ""
    disp_line = ""
    ips: list[str] = []

    for raw in out.splitlines():
        line = raw.strip()
        if line in {"__KV__", "__BAT__", "__MEM__", "__DISK__", "__DISP__", "__NET__"}:
            section_mode = line
            continue
        if not line:
            continue
        if section_mode == "__KV__" and "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = _valid_param(v)
        elif section_mode == "__BAT__" and ":" in line:
            k, v = line.split(":", 1)
            if k.strip() in {"capacity", "chargingStatus", "pluggedType", "temperature"}:
                bat[k.strip()] = v.strip()
        elif section_mode == "__MEM__" and ":" in line:
            k, v = line.split(":", 1)
            if k.strip() in {"MemTotal", "MemAvailable"}:
                m = re.search(r"(\d+)", v)
                if m:
                    mem[k.strip()] = int(m.group(1))
        elif section_mode == "__DISK__" and not disk_line and line.endswith("/data"):
            disk_line = line
        elif section_mode == "__DISP__" and not disp_line and "Width:" in line and "Height:" in line:
            disp_line = line
        elif section_mode == "__NET__":
            for m in re.finditer(r"\binet\s+(?:addr:)?(\d+\.\d+\.\d+\.\d+)\b", line):
                ip = m.group(1)
                if _valid_lan_ip(ip) and ip not in ips:
                    ips.append(ip)

    sections: list[dict[str, Any]] = []

    dev_items: list[list[str]] = []
    retail = kv.get("market") or kv.get("name")
    if retail:
        dev_items.append(["名称", retail])
    if kv.get("brand"):
        dev_items.append(["品牌", kv["brand"]])
    if kv.get("model"):
        dev_items.append(["型号", kv["model"]])
    marker_val = kv.get("marker", "").strip()
    if marker_val and not re.fullmatch(r"[\w-]+", marker_val):
        marker_val = ""
    resolved_serial = kv.get("serial") or (serial if ":" not in serial else "") or marker_val
    if resolved_serial:
        dev_items.append(["序列号", resolved_serial])
    if dev_items:
        sections.append({"title": "设备", "items": dev_items})

    sys_items: list[list[str]] = []
    if kv.get("sw_ver"):
        sys_items.append(["系统版本", kv["sw_ver"]])
    if kv.get("os_full"):
        sys_items.append(["内核标识", kv["os_full"]])
    if kv.get("api_ver"):
        sys_items.append(["API 版本", kv["api_ver"]])
    if kv.get("abi") or kv.get("arch"):
        sys_items.append(["架构", kv.get("abi") or kv.get("arch", "")])
    if sys_items:
        sections.append({"title": "系统", "items": sys_items})

    bat_items: list[list[str]] = []
    if bat.get("capacity", "").isdigit():
        bat_items.append(["电量", f"{bat['capacity']}%"])
    plugged = int(bat.get("pluggedType", "0") or 0) if bat.get("pluggedType", "").isdigit() else 0
    chg = int(bat.get("chargingStatus", "0") or 0) if bat.get("chargingStatus", "").isdigit() else 0
    if bat:
        charging = plugged > 0 or chg in (1, 3)
        bat_items.append(["状态", "正在充电" if charging else "未充电"])
    if bat.get("temperature", "").lstrip("-").isdigit():
        bat_items.append(["温度", f"{int(bat['temperature']) / 10.0:.1f} °C"])
    if bat_items:
        sections.append({"title": "电池", "items": bat_items})

    hw_items: list[list[str]] = []
    if mem.get("MemTotal"):
        total_str = _format_gib(mem["MemTotal"])
        if mem.get("MemAvailable"):
            avail_str = _format_gib(mem["MemAvailable"])
            hw_items.append(["内存", f"{total_str}（可用 {avail_str}）"])
        else:
            hw_items.append(["内存", total_str])
    if disk_line:
        cols = disk_line.split()
        if len(cols) >= 4 and cols[1].isdigit() and cols[2].isdigit():
            total_kb = int(cols[1])
            used_kb = int(cols[2])
            hw_items.append(["存储", f"已用 {_format_gib(used_kb)} / 共 {_format_gib(total_kb)}"])
    if hw_items:
        sections.append({"title": "硬件与存储", "items": hw_items})

    net_items: list[list[str]] = []
    if disp_line:
        m = re.search(r"Width:\s*(\d+)[,\s]+Height:\s*(\d+)", disp_line)
        if m:
            net_items.append(["分辨率", f"{m.group(1)} × {m.group(2)}"])
    if ips:
        net_items.append(["局域网 IP", "、".join(ips)])
    if net_items:
        sections.append({"title": "屏幕与网络", "items": net_items})

    return sections
