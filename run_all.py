#!/usr/bin/env python3
"""
run_all.py  --  run the certification steps 01-06 in order and write one
combined pass/fail report.

Each step is executed as its own subprocess (so its logging, screenshots and
exit code stay intact) with output streamed live, so you still see the on-device
dwells. Step 01 (clean-state) is a GATE: if it fails the run stops unless you
pass --force.

Usage:
  python3 run_all.py                 # full run, stop if clean-state fails
  python3 run_all.py --force         # run every step regardless of 01
  python3 run_all.py --only 02,05    # just those steps
  python3 run_all.py --skip 04       # everything except MMS
"""
import argparse
import datetime as dt
import subprocess
import sys
import time
from pathlib import Path

import common as c

HERE = Path(__file__).resolve().parent

STEPS = [
    ("01", "01_confirm_state.py", "Clean-state confirmation"),
    ("02", "02_send_sms.py",      "Send SMS"),
    ("03", "03_send_long_sms.py", "Send long (multipart) SMS"),
    ("04", "04_send_mms.py",      "Send MMS"),
    ("05", "05_call.py",          "Voice call"),
    ("06", "06_data_test.py",     "Mobile data"),
]


def parse_args():
    ap = argparse.ArgumentParser(description="Run the ADB device-cert suite.")
    ap.add_argument("--force", action="store_true",
                    help="continue even if clean-state (01) fails")
    ap.add_argument("--only", help="comma list of step numbers to run, e.g. 02,05")
    ap.add_argument("--skip", help="comma list of step numbers to skip, e.g. 04")
    return ap.parse_args()


def selected(args):
    only = {s.strip().zfill(2) for s in args.only.split(",")} if args.only else None
    skip = {s.strip().zfill(2) for s in args.skip.split(",")} if args.skip else set()
    out = []
    for num, script, label in STEPS:
        if only is not None and num not in only:
            continue
        if num in skip:
            continue
        out.append((num, script, label))
    return out


def newest_log(stem: str, after: float):
    logs = sorted((c.LOG_DIR).glob(f"{stem}_*.log"),
                  key=lambda p: p.stat().st_mtime)
    logs = [p for p in logs if p.stat().st_mtime >= after - 1]
    return logs[-1].name if logs else "-"


def run_step(script: str):
    start = time.time()
    proc = subprocess.run([sys.executable, str(HERE / script)], cwd=HERE)
    return proc.returncode, time.time() - start


def write_report(cfg, rows, verdict, path: Path):
    dev = cfg.get("device", {})
    spec = dev.get("spec", {})
    lines = []
    lines.append("# Device Certification Report")
    lines.append("")
    lines.append(f"- Run time : {c.now_stamp()}")
    lines.append(f"- Device   : {spec.get('make','?')} {spec.get('model','?')} "
                 f"(Android {spec.get('android_version','?')})")
    lines.append(f"- Serial   : {dev.get('serial') or 'auto-detected'}")
    lines.append(f"- IMEI     : {spec.get('imei') or '-'}")
    lines.append(f"- Witness  : {cfg['witness']['msisdn']}")
    lines.append(f"- Overall  : **{verdict}**")
    lines.append("")
    lines.append("| Step | Description | Result | Exit | Duration | Log |")
    lines.append("|------|-------------|--------|------|----------|-----|")
    for num, label, result, rc, dur, log in rows:
        lines.append(f"| {num} | {label} | {result} | {rc} | {dur:.1f}s | {log} |")
    lines.append("")
    lines.append("Individual logs: `logs/`   Screenshots: `logs/screenshots/`")
    lines.append("")
    lines.append("Note: SMS uses a compose-emptied heuristic and MMS has no "
                 "adb-shell delivery signal, so confirm receipt on the witness "
                 "handset. Screenshots are attached per step as evidence.")
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    args = parse_args()
    cfg = c.load_config()
    log, _ = c.setup_logging("run_all")
    steps = selected(args)
    log.info("plan: %s", ", ".join(n for n, _, _ in steps))

    rows = []
    aborted = False
    try:
        for num, script, label in steps:
            log.info("#" * 70)
            log.info("STEP %s  %s", num, label)
            log.info("#" * 70)
            start = time.time()
            rc, dur = run_step(script)
            result = "PASS" if rc == 0 else "FAIL"
            log_name = newest_log(Path(script).stem, start)
            rows.append((num, label, result, rc, dur, log_name))
            log.info("STEP %s -> %s (exit %s, %.1fs)", num, result, rc, dur)

            if num == "01" and rc != 0 and not args.force:
                log.error("clean-state FAILED -> aborting (use --force to override)")
                aborted = True
                break
    except KeyboardInterrupt:
        log.warning("interrupted by operator")
        aborted = True

    ran = {r[0] for r in rows}
    for num, label, _ in steps:
        if num not in ran:
            rows.append((num, label, "SKIP", "-", 0.0, "-"))
    rows.sort(key=lambda r: r[0])

    any_fail = any(r[2] == "FAIL" for r in rows)
    verdict = "ABORTED" if aborted else ("FAIL" if any_fail else "PASS")

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    report = c.LOG_DIR / f"cert_report_{stamp}.md"
    write_report(cfg, rows, verdict, report)

    log.info("=" * 70)
    for num, label, result, rc, dur, _ in rows:
        log.info("  %s  %-28s %s", num, label, result)
    log.info("OVERALL: %s", verdict)
    log.info("report -> %s", report)
    sys.exit(0 if verdict == "PASS" else 1)


if __name__ == "__main__":
    main()
