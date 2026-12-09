#!/bin/sh
set -eu

APP_PROJECT_DIR="$1"
PBXPROJ="$APP_PROJECT_DIR/tlum.xcodeproj"
DERIVED_DATA="$RUNNER_TEMP/tlum-ios-simulator"
LOG="$RUNNER_TEMP/tlum-ios-simulator.log"
BUNDLE_ID="com.tercad.tlum"

if [ ! -d "$PBXPROJ" ]; then
  echo "::error::iOS Xcode project not found at $PBXPROJ" >&2
  exit 1
fi

SCHEME=$(python3 - "$PBXPROJ" <<'PY'
import json
import subprocess
import sys

project = sys.argv[1]
result = subprocess.run(
    ["xcodebuild", "-project", project, "-list", "-json"],
    check=True,
    capture_output=True,
    text=True,
)
schemes = json.loads(result.stdout)["project"]["schemes"]
print(next((scheme for scheme in schemes if scheme.lower() == "tlum"), schemes[0]))
PY
)

SIMULATOR_ARCH=$(uname -m)
case "$SIMULATOR_ARCH" in
  arm64)
    ;;
  x86_64)
    echo "::error::Kivy-iOS simulator smoke testing requires an arm64 macOS runner; x86_64 simulator architectures are not built by the current recipes" >&2
    exit 1
    ;;
  *)
    echo "::error::Unsupported macOS architecture: $SIMULATOR_ARCH" >&2
    exit 1
    ;;
esac

xcodebuild \
  -project "$PBXPROJ" \
  -scheme "$SCHEME" \
  -sdk iphonesimulator \
  -configuration Debug \
  -derivedDataPath "$DERIVED_DATA" \
  ARCHS="$SIMULATOR_ARCH" \
  VALID_ARCHS="$SIMULATOR_ARCH" \
  ONLY_ACTIVE_ARCH=NO \
  EXCLUDED_ARCHS=x86_64 \
  CODE_SIGNING_ALLOWED=NO \
  CODE_SIGNING_REQUIRED=NO \
  build

APP_PATH=$(find "$DERIVED_DATA" -path "*/Debug-iphonesimulator/tlum.app" -print -quit)
if [ -z "$APP_PATH" ]; then
  echo "::error::Simulator application bundle was not produced" >&2
  exit 1
fi

UDID=$(python3 - <<'PY'
import json
import subprocess

result = subprocess.run(["xcrun", "simctl", "list", "devices", "available", "-j"], check=True, capture_output=True, text=True)
devices = json.loads(result.stdout)["devices"]
for runtime_devices in devices.values():
    for device in runtime_devices:
        if device.get("isAvailable") and "iPhone" in device.get("name", ""):
            print(device["udid"])
            raise SystemExit
raise SystemExit("No available iPhone simulator found")
PY
)

xcrun simctl boot "$UDID" 2>/dev/null || true
xcrun simctl bootstatus "$UDID" -b
xcrun simctl install "$UDID" "$APP_PATH"
# Let SpringBoard and system services settle before launching.
sleep 20

SCREENSHOT="${RUNNER_TEMP:-/tmp}/tlum_ios_smoke.png"
CRASH_LOG="${RUNNER_TEMP:-/tmp}/tlum-ios-simulator.crash.log"
APP_LOG="${RUNNER_TEMP:-/tmp}/tlum-ios-simulator.app.log"
: >"$APP_LOG"
xcrun simctl spawn "$UDID" log stream --style compact --predicate 'processImagePath CONTAINS "tlum" OR eventMessage CONTAINS "tlum" OR process CONTAINS "tlum"' >"$APP_LOG" 2>&1 &
LOG_STREAM_PID=$!

CONSOLE_LOG="${RUNNER_TEMP:-/tmp}/tlum-ios-simulator.console.log"
: >"$CONSOLE_LOG"

python3 - "$UDID" "$BUNDLE_ID" "$LOG" "$CONSOLE_LOG" <<'PY'
import subprocess
import sys
import re
import time

udid, bundle_id, log_path, console_path = sys.argv[1:5]
output = ""
for attempt in range(1, 4):
    try:
        result = subprocess.run(
            ["xcrun", "simctl", "launch", f"--stdout={console_path}", f"--stderr={console_path}", udid, bundle_id],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=90,
            check=False,
        )
        output = result.stdout
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        output = out.decode() if isinstance(out, bytes) else out
        output += f"\nsimctl launch attempt {attempt} timed out\n"
    if re.search(r"(?m)^" + re.escape(bundle_id) + r":\s*\d+\s*$", output):
        break
    print(f"Launch attempt {attempt} failed: {output.strip()}", file=sys.stderr)
    time.sleep(10)

with open(log_path, "w", encoding="utf-8") as log:
    log.write(output)
PY

LAUNCH_PID=$(python3 - "$LOG" <<'PY'
import re
import sys

with open(sys.argv[1], "r", encoding="utf-8", errors="replace") as log:
    output = log.read()

match = re.search(r"(?m)^com\.tercad\.tlum:\s*(\d+)\s*$", output)
if match:
    print(match.group(1))
PY
)
if [ -z "$LAUNCH_PID" ]; then
  sleep 2
  kill "$LOG_STREAM_PID" 2>/dev/null || true
  wait "$LOG_STREAM_PID" 2>/dev/null || true
  echo "::error::Tlum launch did not return a process PID" >&2
  echo "Launch output:" >&2
  cat "$LOG" >&2
  echo "App log:" >&2
  cat "$APP_LOG" >&2
  xcrun simctl spawn "$UDID" log show --last 60s --style compact 2>/dev/null >"$CRASH_LOG" || true
  xcrun simctl spawn "$UDID" log show --last 30s --style compact 2>/dev/null |
    grep -Ei 'tlum|fatal|crash|exception|python|libpython|exc_|signal' | tail -150 >&2 || true
  exit 1
fi

echo "Tlum launched with simulator PID $LAUNCH_PID"
# `simctl spawn ps` is unreliable inside the simulator, so rely on SpringBoard reporting the exit.
APP_RUNNING=true
for attempt in $(seq 1 15); do
  if grep -Eq "Process exited.*com\.tercad\.tlum.*:$LAUNCH_PID|Process exited.*app<com\.tercad\.tlum>:$LAUNCH_PID" "$APP_LOG"; then
    APP_RUNNING=false
    break
  fi
  sleep 1
done

if [ "$APP_RUNNING" != "true" ]; then
  sleep 2
  kill "$LOG_STREAM_PID" 2>/dev/null || true
  wait "$LOG_STREAM_PID" 2>/dev/null || true

  echo "::error::Tlum exited before the simulator smoke-test completed" >&2
  echo "=== App stdout/stderr ===" >&2
  cat "$CONSOLE_LOG" >&2 || true
  sleep 5

  # Running the binary directly prints dyld/runtime errors to stderr, which simctl launch hides.
  APP_BIN="$APP_PATH/$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP_PATH/Info.plist")"
  echo "=== Direct run of $APP_BIN ===" >&2
  DIRECT_LOG="${RUNNER_TEMP:-/tmp}/tlum-ios-simulator.direct.log"
  { SIMCTL_CHILD_DYLD_PRINT_LIBRARIES=1 SIMCTL_CHILD_DYLD_PRINT_ENV=1 \
      perl -e 'alarm 20; exec @ARGV' xcrun simctl spawn "$UDID" "$APP_BIN"; echo "exit status: $?"; } >"$DIRECT_LOG" 2>&1 || true
  tail -n 80 "$DIRECT_LOG" >&2
  echo "=== Linked libraries ===" >&2
  otool -L "$APP_BIN" >&2 || true
  echo "=== Bundle contents ===" >&2
  ls -la "$APP_PATH" "$APP_PATH/Frameworks" >&2 2>&1 || true
  xcrun simctl spawn "$UDID" log show --last 30s --style compact 2>/dev/null |
    grep -Ei "tlum|com\\.tercad\\.tlum|fatal|crash|exception|python|libpython|sig(trap|abrt|bus)|dyld|assert" |
    tail -300 >&2 || true

  CRASH_DIRS="$HOME/Library/Logs/DiagnosticReports
$HOME/Library/Developer/CoreSimulator/Devices/$UDID/data/Library/Logs/CrashReporter
$HOME/Library/Developer/CoreSimulator/Devices/$UDID/data/Containers/Shared/AppGroup
$HOME/Library/Logs/CrashReporter"
  mkdir -p "$RUNNER_TEMP/tlum-ios-crash-reports"
  for _ in $(seq 1 10); do
    ls "$HOME/Library/Logs/DiagnosticReports" 2>/dev/null | grep -qi tlum && break
    sleep 2
  done
  for root in $CRASH_DIRS; do
    if [ -d "$root" ]; then
      find "$root" -type f \( -name '*tlum*' -o -name '*.ips' -o -name '*.crash' \) \
        -exec cp -f {} "$RUNNER_TEMP/tlum-ios-crash-reports/" \; 2>/dev/null || true
    fi
  done

  find "$RUNNER_TEMP/tlum-ios-crash-reports" -type f -name '*tlum*' -exec sh -c 'echo "=== $1 ==="; head -c 6000 "$1"' _ {} \; >&2 || true
  exit 1
fi

xcrun simctl io "$UDID" screenshot "$SCREENSHOT"
kill "$LOG_STREAM_PID" 2>/dev/null || true
wait "$LOG_STREAM_PID" 2>/dev/null || true

cat "$LOG"

if [ ! -s "$SCREENSHOT" ]; then
  echo "::error::iOS simulator screenshot was not captured" >&2
  exit 1
fi

if grep -h -nEi 'Fatal Python error|Traceback \\(most recent call last\\)|SIGABRT|EXC_(CRASH|BAD_|CORRUPTION)|Application crashed|=== APP CRASHED ===|Fatal signal|com\.tercad\.tlum.*(crashed|exception)' "$LOG" "$APP_LOG" "$CONSOLE_LOG" 2>/dev/null; then
  echo "::error::iOS simulator launch crashed" >&2
  exit 1
fi

xcrun simctl terminate "$UDID" "$BUNDLE_ID" >/dev/null 2>&1 || true
echo "iOS simulator smoke test passed"
