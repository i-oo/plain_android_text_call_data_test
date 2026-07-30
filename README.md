# Android ADB device-certification scripts

Simple, standalone-ish Python scripts driving an Android DUT over an ADB/USB
connection (USB debugging on). Each does one thing; all share `common.py`.

## Setup
1. `pip install pyyaml`  (only external dependency)
2. `adb` on PATH; DUT connected and authorised (`adb devices` shows `device`).
3. Edit **device.yaml** — at minimum `witness.msisdn`, and confirm the
   thresholds/timeouts. If a script can't find a Send/Call button, add your
   handset's package + resource-ids under `apps:` (find them with
   `adb shell uiautomator dump && adb shell cat /sdcard/window_dump.xml`).

## Run (in order)
```
python3 01_confirm_state.py     # clean-state gate (exit 0 = clean)
python3 02_send_sms.py          # standard SMS -> witness
python3 03_send_long_sms.py     # multipart SMS -> witness
python3 04_send_mms.py          # MMS w/ image -> witness
python3 05_call.py              # voice call, hold, hang up
python3 06_data_test.py         # data over cellular (browser + ping)
```

## Run everything at once (`run_all.py`)
`run_all.py` chains steps 01→06 in order, each as its own subprocess with output
streamed live (so you still see the on-device dwells), and writes one combined
report to `logs/cert_report_<timestamp>.md` (device spec, witness, per-step
result / exit code / duration / log filename, and overall PASS / FAIL / ABORTED).

Step **01 (clean-state) is a gate**: if it fails, the run stops unless you pass
`--force`. Ctrl-C is caught and still writes a partial report with the remaining
steps marked SKIP.

### Flags
| Flag            | Effect                                                      |
|-----------------|-------------------------------------------------------------|
| `--force`       | Continue the run even if clean-state (01) fails             |
| `--only 02,05`  | Run only the listed step numbers                            |
| `--skip 04`     | Run everything except the listed step numbers               |
| `-h`, `--help`  | Show usage                                                  |

### Examples
```
python3 run_all.py                 # full gated run (stops if 01 fails)
python3 run_all.py --force         # run all six regardless of clean-state
python3 run_all.py --only 02,03    # just the two SMS tests
python3 run_all.py --skip 04       # full run but skip MMS

# target a specific handset when several are attached:
ANDROID_SERIAL=RF8N20XXXXX python3 run_all.py
```

Sample console tail:
```
  01  Clean-state confirmation     PASS
  02  Send SMS                     PASS
  03  Send long (multipart) SMS    PASS
  04  Send MMS                     FAIL
  05  Voice call                   PASS
  06  Mobile data                  PASS
OVERALL: FAIL
report -> logs/cert_report_20260730_022804.md
```


## How the actions work (points 2–6)
Each uses the DUT's **default** app, resolved via Android roles
(`cmd role get-role-holders …`, with older-Android fallbacks). The action:
1. fires an `am start` intent that pre-fills the default app, tries the hook's
   keyevents; then 2. if unverified, does `uiautomator dump` and taps the
   Send/Call button using the **per-package hook** in `device.yaml` (the
   "switch": matched package → its selectors, else the `default` block).

## Output
- Verbose logs: `logs/<script>_<timestamp>.log` (DEBUG incl. every adb command).
- Console shows INFO + visible countdown dwells so you can watch the device.
- Screenshots at each step: `logs/screenshots/`.

## Honest limitations
- Signal/lock/volume readings are OEM/version-dependent; raw values are logged.
- There is no reliable adb-shell "SMS/MMS delivered" signal. SMS uses a
  compose-field-emptied heuristic; MMS success must be confirmed on the witness.
  Screenshots are captured as evidence for all of them.
- `ACTION_CALL` places the call directly; if a build blocks it, the script
  falls back to `ACTION_DIAL` + tapping the Call button.
