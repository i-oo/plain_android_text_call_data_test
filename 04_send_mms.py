#!/usr/bin/env python3
"""
04_send_mms.py  --  send an MMS (image attachment + text) to the witness.

MMS-by-intent is the least uniform of these actions across OEMs, so this is
best-effort with loud logging:
  1. Ensure an image exists on the DUT (push assets/mms_test.jpg, or if that's
     missing, capture the current screen as the attachment).
  2. Media-scan it so the gallery/messaging app can resolve a content:// URI.
  3. Fire a SEND intent (image/*) with recipient + body into the default SMS app.
  4. Keyevents (best-effort) then uiautomator-tap the Send button.
There is no reliable programmatic 'MMS delivered' signal from adb-shell, so the
witness handset is the source of truth. Screenshots are captured as evidence.
"""
import os
import re
import subprocess
import sys

import common as c


def ensure_local_image(cfg, log):
    local = c.HERE / cfg["messages"]["mms_image_local"]
    if local.exists():
        log.info("using existing MMS asset: %s", local)
        return local
    local.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image  # optional
        Image.new("RGB", (640, 480), (0, 90, 170)).save(local, "JPEG")
        log.info("generated MMS asset with PIL: %s", local)
        return local
    except Exception as e:  # noqa: BLE001
        log.info("PIL unavailable (%s); will capture a device screenshot instead", e)
        return None


def push_or_capture_image(adb, cfg, log):
    dev_path = cfg["messages"]["mms_image_device"]
    local = ensure_local_image(cfg, log)
    if local:
        adb.raw(["push", str(local), dev_path], check=False)
    else:
        # fall back: screencap straight to the device path
        adb.shell(f"screencap -p {c.dq(dev_path)}")
    # media-scan so a content:// uri becomes resolvable
    adb.shell(
        "am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE "
        f"-d file://{dev_path}"
    )
    return dev_path


def content_uri_for(adb, dev_path, log):
    out = adb.shell_out(
        "content query --uri content://media/external/images/media "
        f'--projection _id --where "_data=\'{dev_path}\'"'
    )
    m = re.search(r"_id=(\d+)", out)
    if m:
        uri = f"content://media/external/images/media/{m.group(1)}"
        log.info("resolved attachment content uri: %s", uri)
        return uri
    log.info("no media content uri yet; will use file:// uri")
    return f"file://{dev_path}"


def send_mms(adb, cfg, log):
    msisdn = cfg["witness"]["msisdn"]
    body = cfg["messages"]["mms_body"].format(ts=c.now_stamp())
    pkg = c.get_default_app(adb, "sms", log)
    hook = c.resolve_hook(cfg, "sms", pkg)
    send_hook = hook.get("send", {})

    dev_path = push_or_capture_image(adb, cfg, log)
    uri = content_uri_for(adb, dev_path, log)

    log.info("composing MMS to %s via %s (attach=%s)", msisdn, pkg, uri)
    adb.shell(
        "am start -a android.intent.action.SEND -t image/jpeg "
        "--grant-read-uri-permission "
        f"--eu android.intent.extra.STREAM {uri} "
        f"-e address {msisdn} --es sms_body {c.dq(body)}"
    )
    c.wait(cfg["timeouts"]["action_dwell"], "let MMS compose screen render", log)
    adb.screencap("04_mms_compose")

    c.try_keyevents(adb, send_hook.get("keyevents"), log)
    c.wait(cfg["timeouts"]["short_dwell"], "check keyevent send", log)

    sent = c.compose_is_empty(adb, hook, log)
    if not sent:
        log.info("uiautomator fallback for MMS Send")
        if not c.tap_button_from_hook(adb, send_hook, log, "MMS Send button"):
            log.error("could not locate MMS Send button")
            adb.screencap("04_mms_fail")
            return False
        c.wait(cfg["timeouts"]["short_dwell"], "post-send settle", log)

    adb.screencap("04_mms_after")
    log.info("MMS send attempted -> confirm receipt on the witness handset")
    return True


def main():
    cfg = c.load_config()
    log, _ = c.setup_logging("04_send_mms")
    adb = c.Adb(c.pick_serial(cfg, log), log, cfg["timeouts"]["adb_cmd"])
    c.prep(adb, cfg, log)

    ok = send_mms(adb, cfg, log)
    log.info("RESULT: %s", "PASS (attempted)" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
