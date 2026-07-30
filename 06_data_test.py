#!/usr/bin/env python3
"""
06_data_test.py  --  verify mobile DATA works.

Ensures Wi-Fi is OFF (so traffic goes over cellular), opens the DUT's DEFAULT
browser at a search URL, waits (visible dwell) and confirms the page rendered by
looking for expected text in the UI dump. Also runs an on-device ping as a hard
connectivity signal. Either signal passing is logged; both are reported.
"""
import re
import sys

import common as c


def ensure_wifi_off(adb, cfg, log):
    if not cfg["data_test"].get("disable_wifi", True):
        return
    on = adb.shell_out("settings get global wifi_on").strip() == "1"
    if on:
        log.info("Wi-Fi is ON -> disabling so data uses cellular")
        adb.shell("svc wifi disable")
        c.wait(cfg["timeouts"]["short_dwell"], "wifi to drop", log)
    else:
        log.info("Wi-Fi already off")


def browser_check(adb, cfg, log):
    pkg = c.get_default_app(adb, "browser", log)
    url = cfg["data_test"]["url"]
    log.info("opening %s in %s", url, pkg)
    adb.shell(f"am start -a android.intent.action.VIEW -d {c.dq(url)}")
    c.wait(cfg["timeouts"]["data_page_load"], "page load", log)
    adb.screencap("06_browser")

    xml = c.ui_dump(adb, log)
    wants = cfg["data_test"]["expect_text_any"]
    hit = next((w for w in wants if w.lower() in xml.lower()), None)
    if hit:
        log.info("browser PASS: found %r in rendered page", hit)
        return True
    log.warning("browser check: none of %s found in UI dump", wants)
    return False


def ping_check(adb, cfg, log):
    host = cfg["data_test"]["ping_host"]
    n = cfg["data_test"]["ping_count"]
    out = adb.shell_out(f"ping -c {n} {host}", timeout=cfg["timeouts"]["adb_cmd"])
    m = re.search(r"(\d+)% packet loss", out)
    loss = int(m.group(1)) if m else 100
    log.info("ping %s: %d%% packet loss", host, loss)
    return loss < 100


def main():
    cfg = c.load_config()
    log, _ = c.setup_logging("06_data_test")
    adb = c.Adb(c.pick_serial(cfg, log), log, cfg["timeouts"]["adb_cmd"])
    c.prep(adb, cfg, log)

    ensure_wifi_off(adb, cfg, log)
    p = ping_check(adb, cfg, log)
    b = browser_check(adb, cfg, log)

    ok = p or b
    log.info("DATA: ping=%s browser=%s", "OK" if p else "fail",
             "OK" if b else "fail")
    log.info("RESULT: %s", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
