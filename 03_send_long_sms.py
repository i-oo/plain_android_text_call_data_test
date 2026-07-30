#!/usr/bin/env python3
"""
03_send_long_sms.py  --  send a long, multi-segment SMS to the witness.

Builds a body from `long_sms_line` repeated `long_sms_repeat` times so it
exceeds the 160-char single-segment limit, then sends it exactly like 02 via
the DUT's default SMS app. Logs the expected concatenated-segment count.
"""
import sys

import importlib

import common as c


def build_long_body(cfg):
    return cfg["messages"]["long_sms_body"]


def expected_segments(body):
    L = len(body)
    if L <= 160:
        return 1
    # GSM concatenated SMS: 153 usable chars per segment
    return (L + 152) // 153


def main():
    cfg = c.load_config()
    log, _ = c.setup_logging("03_send_long_sms")
    adb = c.Adb(c.pick_serial(cfg, log), log, cfg["timeouts"]["adb_cmd"])
    c.prep(adb, cfg, log)

    body = build_long_body(cfg)
    log.info("long body length=%d chars, expected segments~=%d",
             len(body), expected_segments(body))

    # reuse the exact send routine from script 02 (module name starts with a
    # digit, so it must be imported dynamically)
    send_mod = importlib.import_module("02_send_sms")
    ok = send_mod.send_sms(adb, cfg, log, body)
    log.info("RESULT: %s", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
