#!/usr/bin/env python3
"""
05_call.py  --  place a voice call to the witness, hold it, then hang up.

Primary path: ACTION_CALL routes through the DUT's default dialer/telecom and
dials immediately (adb shell holds CALL_PHONE), so no Send/Call tap is needed.
Verifies off-hook via telephony.registry call state. Falls back to ACTION_DIAL
+ uiautomator tap on the dialer's Call button if ACTION_CALL is blocked.
Ends the call with KEYCODE_ENDCALL (from the hook).
"""
import re
import sys
import time

import common as c


def call_state(adb):
    """0 idle, 1 ringing, 2 off-hook (in call); None if unknown."""
    out = adb.shell_out("dumpsys telephony.registry")
    m = re.search(r"mCallState=(\d+)", out)
    return int(m.group(1)) if m else None


def wait_offhook(adb, log, seconds=10):
    for _ in range(seconds):
        st = call_state(adb)
        log.debug("call_state=%s", st)
        if st == 2:
            return True
        time.sleep(1)
    return False


def place_call(adb, cfg, log):
    msisdn = cfg["witness"]["msisdn"]
    pkg = c.get_default_app(adb, "dialer", log)
    hook = c.resolve_hook(cfg, "dialer", pkg)

    log.info("placing call to %s via %s (ACTION_CALL)", msisdn, pkg)
    adb.shell(f"am start -a android.intent.action.CALL -d tel:{msisdn}")
    c.wait(cfg["timeouts"]["short_dwell"], "dialer launch", log)
    adb.screencap("05_call_dialing")

    if not wait_offhook(adb, log, seconds=8):
        log.info("not off-hook yet -> ACTION_DIAL + uiautomator Call fallback")
        adb.shell(f"am start -a android.intent.action.DIAL -d tel:{msisdn}")
        c.wait(cfg["timeouts"]["short_dwell"], "dialpad render", log)
        c.tap_button_from_hook(adb, hook.get("call", {}), log, "Call button")
        wait_offhook(adb, log, seconds=8)

    st = call_state(adb)
    log.info("call state after dial: %s", st)
    connected = (st == 2)

    dur = cfg["timeouts"]["call_duration"]
    c.wait(dur, f"hold call for {dur}s", log)
    adb.screencap("05_call_active")

    log.info("ending call (KEYCODE_ENDCALL)")
    c.try_keyevents(adb, hook.get("end", {}).get("keyevents", ["6"]), log)
    c.wait(cfg["timeouts"]["short_dwell"], "confirm hang-up", log)

    end_st = call_state(adb)
    log.info("call state after hang-up: %s", end_st)
    adb.screencap("05_call_ended")
    return connected and (end_st == 0 or end_st is None)


def main():
    cfg = c.load_config()
    log, _ = c.setup_logging("05_call")
    adb = c.Adb(c.pick_serial(cfg, log), log, cfg["timeouts"]["adb_cmd"])
    c.prep(adb, cfg, log)

    ok = place_call(adb, cfg, log)
    log.info("RESULT: %s", "PASS" if ok else "FAIL (check witness / call state)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
