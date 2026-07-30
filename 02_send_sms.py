#!/usr/bin/env python3
"""
02_send_sms.py  --  send a standard (single-segment) SMS to the witness.

Flow: SENDTO intent pre-fills the DUT's DEFAULT SMS app with recipient + body,
try the hook's keyevents, verify (compose field emptied), else uiautomator-tap
the Send button from the per-package hook.
"""
import sys

import common as c


def send_sms(adb, cfg, log, body):
    msisdn = cfg["witness"]["msisdn"]
    pkg = c.get_default_app(adb, "sms", log)
    hook = c.resolve_hook(cfg, "sms", pkg)
    send_hook = hook.get("send", {})

    log.info("composing SMS to %s via %s: %r", msisdn, pkg, body)
    adb.shell(
        "am start -a android.intent.action.SENDTO "
        f"-d sms:{msisdn} --es sms_body {c.dq(body)}"
    )
    c.wait(cfg["timeouts"]["action_dwell"], "let compose screen render", log)
    adb.screencap("02_sms_compose")

    # fast path: keyevents
    c.try_keyevents(adb, send_hook.get("keyevents"), log)
    c.wait(cfg["timeouts"]["short_dwell"], "check if keyevent sent it", log)

    sent = c.compose_is_empty(adb, hook, log)
    if sent:
        log.info("verified via keyevent path (compose emptied)")
    else:
        log.info("keyevent path unconfirmed -> uiautomator fallback")
        if not c.tap_button_from_hook(adb, send_hook, log, "SMS Send button"):
            log.error("could not send SMS: no Send button located")
            adb.screencap("02_sms_fail")
            return False
        c.wait(cfg["timeouts"]["short_dwell"], "post-send settle", log)
        sent = c.compose_is_empty(adb, hook, log)

    adb.screencap("02_sms_after")
    ok = sent is not False       # True or None(unverifiable) -> treat as sent-attempted
    log.info("SMS %s", "SENT (verified)" if sent else "SENT (unverified - check witness)")
    return ok


def main():
    cfg = c.load_config()
    log, _ = c.setup_logging("02_send_sms")
    adb = c.Adb(c.pick_serial(cfg, log), log, cfg["timeouts"]["adb_cmd"])
    c.prep(adb, cfg, log)

    body = cfg["messages"]["sms_body"].format(ts=c.now_stamp())
    ok = send_sms(adb, cfg, log, body)
    log.info("RESULT: %s", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
