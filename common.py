#!/usr/bin/env python3
"""
common.py  --  shared helpers for the Android/ADB device-certification scripts.

Everything here is stdlib + `adb` on PATH, except PyYAML for reading device.yaml
(`pip install pyyaml`). No device-side agent is installed; UI automation uses the
built-in `uiautomator dump`, so it works on a plain USB-debugging connection.

Design used by scripts 02-06:
  1. Fire an `am start` intent (uses the DUT's DEFAULT app) + optional keyevents.
  2. Verify.
  3. If not verified, fall back to `uiautomator dump` and tap the send/call
     button, using a per-package hook looked up from device.yaml.
"""

from __future__ import annotations

import datetime as _dt
import logging
import os
import re
import shlex
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

try:
    import yaml
except ImportError:  # be explicit rather than dying with an opaque traceback
    sys.stderr.write(
        "PyYAML is required to read device.yaml.  Install it with:\n"
        "    pip install pyyaml\n"
    )
    raise

HERE = Path(__file__).resolve().parent
LOG_DIR = HERE / "logs"
SHOT_DIR = LOG_DIR / "screenshots"

# Android role identifiers used for the "default app" lookups.
_ROLE = {
    "dialer": "android.app.role.DIALER",
    "sms": "android.app.role.SMS",
    "browser": "android.app.role.BROWSER",
}
_SECURE_FALLBACK = {
    "dialer": "dialer_default_application",
    "sms": "sms_default_application",
}
_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


# --------------------------------------------------------------------------- #
# Config + logging
# --------------------------------------------------------------------------- #
def load_config(path: str | os.PathLike = None) -> dict:
    path = Path(path) if path else HERE / "device.yaml"
    with open(path, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)
    if not isinstance(cfg, dict):
        raise ValueError(f"{path} did not parse to a mapping")
    return cfg


def setup_logging(name: str) -> tuple[logging.Logger, Path]:
    """DEBUG -> timestamped file, INFO -> console.  Returns (logger, logfile)."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    logfile = LOG_DIR / f"{name}_{stamp}.log"

    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    fh = logging.FileHandler(logfile, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(ch)

    logger.info("=" * 70)
    logger.info("run: %s   log: %s", name, logfile)
    logger.info("=" * 70)
    return logger, logfile


def now_stamp() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# --------------------------------------------------------------------------- #
# Device-shell single-quoting
# --------------------------------------------------------------------------- #
def dq(s: str) -> str:
    """Single-quote a value for the *device* shell (safe for spaces/specials)."""
    return "'" + str(s).replace("'", "'\\''") + "'"


# --------------------------------------------------------------------------- #
# ADB wrapper
# --------------------------------------------------------------------------- #
class Adb:
    def __init__(self, serial: str | None, log: logging.Logger, adb_timeout: int = 60):
        self.serial = serial
        self.log = log
        self.adb_timeout = adb_timeout

    def _base(self) -> list[str]:
        base = ["adb"]
        if self.serial:
            base += ["-s", self.serial]
        return base

    def raw(self, args: list[str], timeout: int | None = None, check: bool = False):
        cmd = self._base() + args
        self.log.debug("ADB %s", " ".join(shlex.quote(c) for c in cmd))
        try:
            p = subprocess.run(
                cmd, capture_output=True, text=True,
                timeout=timeout or self.adb_timeout,
            )
        except subprocess.TimeoutExpired:
            self.log.error("ADB TIMEOUT: %s", " ".join(cmd))
            raise
        out = (p.stdout or "").strip()
        err = (p.stderr or "").strip()
        self.log.debug("  rc=%s", p.returncode)
        if out:
            self.log.debug("  out=%s", out.replace("\n", "\\n"))
        if err:
            self.log.debug("  err=%s", err.replace("\n", "\\n"))
        if check and p.returncode != 0:
            raise RuntimeError(f"adb failed ({p.returncode}): {err or out}")
        return p

    def shell(self, cmd: str, timeout: int | None = None, check: bool = False):
        """Run a single command string in the device shell."""
        return self.raw(["shell", cmd], timeout=timeout, check=check)

    def shell_out(self, cmd: str, timeout: int | None = None) -> str:
        return (self.shell(cmd, timeout=timeout).stdout or "").strip()

    def screencap(self, tag: str) -> Path | None:
        """Grab a PNG screenshot to logs/screenshots/. Returns the path or None."""
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = _dt.datetime.now().strftime("%H%M%S")
        path = SHOT_DIR / f"{tag}_{stamp}.png"
        cmd = self._base() + ["exec-out", "screencap", "-p"]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=self.adb_timeout)
            if p.returncode == 0 and p.stdout:
                path.write_bytes(p.stdout)
                self.log.info("screenshot -> %s", path.name)
                return path
            self.log.warning("screencap failed rc=%s", p.returncode)
        except Exception as e:  # noqa: BLE001
            self.log.warning("screencap error: %s", e)
        return None


def pick_serial(cfg: dict, log: logging.Logger) -> str | None:
    """Resolve which device to talk to: ANDROID_SERIAL > yaml > single attached."""
    env = os.environ.get("ANDROID_SERIAL")
    if env:
        log.info("device serial from ANDROID_SERIAL: %s", env)
        return env
    y = (cfg.get("device") or {}).get("serial")
    if y:
        log.info("device serial from device.yaml: %s", y)
        return y

    p = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=30)
    devs = []
    for line in (p.stdout or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devs.append(parts[0])
    if len(devs) == 1:
        log.info("auto-selected the only attached device: %s", devs[0])
        return devs[0]
    if not devs:
        raise RuntimeError("no authorised adb devices found (check USB debugging / cable)")
    raise RuntimeError(
        f"multiple devices attached {devs}; set device.serial in device.yaml "
        f"or export ANDROID_SERIAL"
    )


# --------------------------------------------------------------------------- #
# Visible dwell so the operator can watch the device
# --------------------------------------------------------------------------- #
def wait(seconds: float, reason: str, log: logging.Logger, step: int = 5) -> None:
    seconds = float(seconds)
    log.info("... waiting %ss  (%s)", int(seconds), reason)
    remaining = seconds
    while remaining > 0:
        chunk = min(step, remaining)
        time.sleep(chunk)
        remaining -= chunk
        if remaining > 0:
            log.info("    %ss remaining ...", int(remaining))
    log.info("... done waiting")


# --------------------------------------------------------------------------- #
# Screen wake / unlock
# --------------------------------------------------------------------------- #
def wake_unlock(adb: Adb, cfg: dict, log: logging.Logger) -> None:
    log.info("waking and unlocking device")
    adb.shell("input keyevent 224")   # KEYCODE_WAKEUP
    time.sleep(1)
    adb.shell("input keyevent 82")    # MENU (dismisses simple keyguard)
    time.sleep(1)
    adb.shell("input swipe 540 1600 540 400 200")  # generic swipe-up
    time.sleep(1)
    pin = (cfg.get("device") or {}).get("unlock_pin")
    if pin:
        log.info("entering unlock PIN")
        adb.shell(f"input text {dq(str(pin))}")
        adb.shell("input keyevent 66")  # ENTER
        time.sleep(1)


def go_home(adb: Adb, cfg: dict, log: logging.Logger) -> None:
    """Return the DUT to its launcher/home screen (belt-and-braces)."""
    log.info("returning to home screen")
    adb.shell("input keyevent 3")   # KEYCODE_HOME
    time.sleep(1)
    adb.shell(
        "am start -a android.intent.action.MAIN "
        "-c android.intent.category.HOME"
    )
    time.sleep(1)


def prep(adb: Adb, cfg: dict, log: logging.Logger) -> None:
    """Standard per-test prep: wake + unlock, then land on the home screen."""
    wake_unlock(adb, cfg, log)
    go_home(adb, cfg, log)


# --------------------------------------------------------------------------- #
# Default-app resolution (the "switch" over Android roles)
# --------------------------------------------------------------------------- #
def get_default_app(adb: Adb, role: str, log: logging.Logger) -> str | None:
    role = role.lower()
    android_role = _ROLE.get(role)
    pkg = None

    if android_role:  # Android 10+ RoleManager
        out = adb.shell_out(f"cmd role get-role-holders {android_role}")
        out = out.strip()
        if out and "Unknown" not in out and "Exception" not in out:
            pkg = out.split()[0].strip().strip(",")

    if not pkg and role in _SECURE_FALLBACK:  # older devices
        out = adb.shell_out(f"settings get secure {_SECURE_FALLBACK[role]}")
        if out and out != "null":
            pkg = out.split("/")[0].strip()

    if not pkg and role == "browser":  # resolve a plain http VIEW
        out = adb.shell_out(
            "cmd package resolve-activity -a android.intent.action.VIEW "
            "-d https://example.com"
        )
        m = re.search(r"packageName=([\w.]+)", out)
        if m:
            pkg = m.group(1)

    log.info("default %-7s app: %s", role, pkg or "UNKNOWN")
    return pkg


def resolve_hook(cfg: dict, category: str, pkg: str | None) -> dict:
    """Look up the per-package hook, falling back to the 'default' entry."""
    apps = (cfg.get("apps") or {}).get(category, {}) or {}
    if pkg and pkg in apps:
        return apps[pkg]
    return apps.get("default", {}) or {}


# --------------------------------------------------------------------------- #
# uiautomator dump + tap
# --------------------------------------------------------------------------- #
def _center(bounds: str):
    m = _BOUNDS_RE.match(bounds or "")
    if not m:
        return None
    x1, y1, x2, y2 = map(int, m.groups())
    return (x1 + x2) // 2, (y1 + y2) // 2


def ui_dump(adb: Adb, log: logging.Logger) -> str:
    for attempt in range(3):
        adb.shell("uiautomator dump /sdcard/window_dump.xml", timeout=30)
        xml = adb.shell_out("cat /sdcard/window_dump.xml", timeout=30)
        if xml.startswith("<?xml") or "<hierarchy" in xml:
            return xml
        log.debug("ui_dump attempt %d empty, retrying", attempt + 1)
        time.sleep(1.5)
    log.warning("ui_dump: could not obtain UI hierarchy")
    return ""


def find_node_center(
    xml: str,
    resource_ids: list[str] | None = None,
    texts: list[str] | None = None,
    descs: list[str] | None = None,
    log: logging.Logger | None = None,
):
    """Return (x, y) center of the first matching node, preferring clickable."""
    if not xml:
        return None
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        if log:
            log.debug("ui xml parse error: %s", e)
        return None

    rids = set(resource_ids or [])
    texts = [t.lower() for t in (texts or [])]
    descs = [d.lower() for d in (descs or [])]

    fallback = None
    for node in root.iter("node"):
        a = node.attrib
        rid = a.get("resource-id", "")
        txt = a.get("text", "").lower()
        dsc = a.get("content-desc", "").lower()
        hit = (
            (rid and rid in rids)
            or (txt and txt in texts)
            or (dsc and (dsc in descs or any(d in dsc for d in descs)))
        )
        if not hit:
            continue
        c = _center(a.get("bounds", ""))
        if c is None:
            continue
        if a.get("clickable") == "true":
            return c
        fallback = fallback or c
    return fallback


def tap(adb: Adb, xy, log: logging.Logger) -> None:
    x, y = xy
    log.info("tap (%d,%d)", x, y)
    adb.shell(f"input tap {x} {y}")


def try_keyevents(adb: Adb, keyevents: list, log: logging.Logger) -> None:
    for k in keyevents or []:
        log.info("keyevent %s", k)
        adb.shell(f"input keyevent {k}")
        time.sleep(1)


def compose_is_empty(adb: Adb, hook: dict, log: logging.Logger) -> bool | None:
    """Heuristic 'was it sent?': the compose field is gone/empty after send.

    Returns True/False, or None when we can't tell (no field id configured)."""
    field_id = hook.get("compose_field_id")
    if not field_id:
        return None
    xml = ui_dump(adb, log)
    if not xml:
        return None
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    for node in root.iter("node"):
        if node.attrib.get("resource-id") == field_id:
            empty = node.attrib.get("text", "") == ""
            log.debug("compose field present, empty=%s", empty)
            return empty
    log.debug("compose field not found -> treating as sent")
    return True  # field vanished (thread view) -> most likely sent


def tap_button_from_hook(
    adb: Adb, sub_hook: dict, log: logging.Logger, what: str = "button"
) -> bool:
    """uiautomator fallback: find & tap a button described by a hook sub-dict."""
    xml = ui_dump(adb, log)
    xy = find_node_center(
        xml,
        resource_ids=sub_hook.get("resource_ids"),
        texts=sub_hook.get("text"),
        descs=sub_hook.get("content_desc"),
        log=log,
    )
    if xy:
        tap(adb, xy, log)
        return True
    log.warning("could not locate %s in UI dump (check hook selectors)", what)
    return False
