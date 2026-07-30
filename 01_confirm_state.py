#!/usr/bin/env python3
"""
01_confirm_state.py  --  confirm the DUT is in a clean, known state.

Checks: battery level ~target, unlocked, free storage > threshold, cellular
service + signal strength, Wi-Fi OFF, media volume, Do-Not-Disturb OFF, and the
default apps for call / SMS-MMS / browsing.

Exit code 0 = all hard checks PASS, 1 = one or more FAIL.
Signal / lock / volume readings are best-effort and vary by OEM & Android
version; raw values are always written to the log so nothing is hidden.
"""
import re
import sys

import common as c


def _num(s, default=None):
    m = re.search(r"-?\d+", s or "")
    return int(m.group()) if m else default


def check_battery(adb, cfg, log):
    out = adb.shell_out("dumpsys battery")
    lm = re.search(r"level:\s*(\d+)", out)
    level = int(lm.group(1)) if lm else None
    st = re.search(r"status:\s*(\d+)", out)
    status_map = {1: "unknown", 2: "charging", 3: "discharging",
                  4: "not charging", 5: "full"}
    status = status_map.get(int(st.group(1)) if st else 0, "?")
    minimum = cfg["clean_state"]["battery"]["min_pct"]
    ok = level is not None and level >= minimum
    return ok, f"level={level}% status={status} (need >= {minimum}%)"


def check_unlocked(adb, cfg, log):
    power = adb.shell_out("dumpsys power")
    win = adb.shell_out("dumpsys window")
    awake = ("mWakefulness=Awake" in power) or ("state=ON" in power)
    m = re.search(r"mDreamingLockscreen=(true|false)", win)
    locked = (m.group(1) == "true") if m else None
    want = cfg["clean_state"]["expect"]["unlocked"]
    if locked is None:
        return None, f"awake={awake} lockscreen=UNKNOWN (want unlocked={want})"
    unlocked = awake and not locked
    return unlocked == want, f"awake={awake} unlocked={unlocked} (want {want})"


def check_storage(adb, cfg, log):
    out = adb.shell_out("df /data")
    line = [l for l in out.splitlines() if l.strip()][-1]
    pct_tok = next((t for t in line.split() if t.endswith("%")), None)
    used = _num(pct_tok)
    free = (100 - used) if used is not None else None
    need = cfg["clean_state"]["storage"]["min_free_pct"]
    ok = free is not None and free > need
    return ok, f"free={free}% (need > {need}%)  [{line.strip()}]"


def check_signal(adb, cfg, log):
    out = adb.shell_out("dumpsys telephony.registry")
    cands = [int(x) for x in re.findall(r"rsrp\s*[=:]\s*(-?\d{2,3})", out)]
    cands += [int(x) for x in re.findall(r"(-?\d{2,3})\s*dBm", out)]
    cands = [d for d in cands if -140 <= d <= -30]
    dbm = max(cands) if cands else None            # strongest sane reading
    in_svc = "mVoiceRegState=0" in out or "getVoiceRegState=0" in out \
        or "InService" in out
    need = cfg["clean_state"]["signal"]["min_dbm"]
    ok = dbm is not None and dbm >= need
    return ok, f"signal={dbm} dBm in_service={in_svc} (need >= {need} dBm)"


def check_wifi(adb, cfg, log):
    want = cfg["clean_state"]["expect"]["wifi_on"]
    on = adb.shell_out("settings get global wifi_on").strip() == "1"
    # remediate: if Wi-Fi must be OFF but is ON, turn it off via command
    if on and not want:
        log.info("Wi-Fi is ON but must be OFF -> disabling (svc wifi disable)")
        adb.shell("svc wifi disable")
        c.wait(cfg["timeouts"]["short_dwell"], "wifi to drop", log)
        on = adb.shell_out("settings get global wifi_on").strip() == "1"
        log.info("Wi-Fi state after disable: %s", "on" if on else "off")
    return on == want, f"wifi_on={on} (want {want})"


def check_dnd(adb, cfg, log):
    zen = _num(adb.shell_out("settings get global zen_mode"), 0)
    zmap = {0: "off", 1: "priority", 2: "total-silence", 3: "alarms-only"}
    off = (zen == 0)
    want_off = cfg["clean_state"]["expect"]["dnd_off"]
    return off == want_off, f"zen_mode={zen} ({zmap.get(zen, '?')}) want_off={want_off}"


def check_volume(adb, cfg, log):
    idx = cfg["clean_state"]["volume"]["stream_index"]
    out = adb.shell_out(f"media volume --stream {idx} --get")
    m = re.search(r"(\d+)\s+in range \[(\d+)\.\.(\d+)\]", out)
    if not m:
        return None, f"volume=UNKNOWN (raw: {out[:60]!r})"
    vol, lo, hi = map(int, m.groups())
    pct = round(100 * (vol - lo) / (hi - lo)) if hi > lo else 0
    tgt = cfg["clean_state"]["volume"]["target_pct"]
    if tgt is None:
        return None, f"volume={vol}/{hi} (~{pct}%) [report only]"
    return abs(pct - tgt) <= 10, f"volume ~{pct}% (want {tgt}+/-10%)"


def check_defaults(adb, cfg, log):
    dialer = c.get_default_app(adb, "dialer", log)
    sms = c.get_default_app(adb, "sms", log)        # SMS app also handles MMS
    browser = c.get_default_app(adb, "browser", log)
    ok = all([dialer, sms, browser])
    return ok, f"dialer={dialer} sms/mms={sms} browser={browser}"


CHECKS = [
    ("battery", check_battery),
    ("unlocked", check_unlocked),
    ("storage", check_storage),
    ("signal", check_signal),
    ("wifi-off", check_wifi),
    ("dnd-off", check_dnd),
    ("volume", check_volume),
    ("defaults", check_defaults),
]


def main():
    cfg = c.load_config()
    log, _ = c.setup_logging("01_confirm_state")
    adb = c.Adb(c.pick_serial(cfg, log), log, cfg["timeouts"]["adb_cmd"])

    c.prep(adb, cfg, log)
    c.wait(cfg["timeouts"]["short_dwell"], "settle before reading state", log)
    adb.screencap("01_state")

    results = []
    for name, fn in CHECKS:
        try:
            ok, detail = fn(adb, cfg, log)
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"ERROR: {e}"
        tag = "PASS" if ok else ("WARN" if ok is None else "FAIL")
        log.info("[%-4s] %-9s %s", tag, name, detail)
        results.append((name, tag))

    hard_fail = any(t == "FAIL" for _, t in results)
    log.info("-" * 70)
    log.info("SUMMARY: %s", "  ".join(f"{n}={t}" for n, t in results))
    log.info("RESULT : %s", "CLEAN-STATE FAIL" if hard_fail else "CLEAN-STATE OK")
    sys.exit(1 if hard_fail else 0)


if __name__ == "__main__":
    main()
