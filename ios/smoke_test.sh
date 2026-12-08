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

SCREENSHOT="${RUNNER_TEMP:-/tmp}/tlum_ios_smoke.png"
python3 - "$UDID" "$BUNDLE_ID" "$LOG" <<'PY'
import subprocess
import sys

udid, bundle_id, log_path = sys.argv[1:4]
process = subprocess.Popen(
    ["xcrun", "simctl", "launch", "--console-pty", udid, bundle_id],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
)
try:
    output, _ = process.communicate(timeout=5)
except subprocess.TimeoutExpired:
    process.terminate()
    try:
        output, _ = process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        output, _ = process.communicate(timeout=5)

with open(log_path, "w", encoding="utf-8") as log:
    log.write(output)
PY

sleep 5
xcrun simctl io "$UDID" screenshot "$SCREENSHOT"

cat "$LOG"

if grep -nEi 'Fatal Python error|Traceback \\(most recent call last\\)|SIGABRT|EXC_(CRASH|BAD_|CORRUPTION)|Terminated|Application crashed|=== APP CRASHED ===' "$LOG"; then
  echo "::error::iOS simulator launch crashed" >&2
  exit 1
fi

xcrun simctl terminate "$UDID" "$BUNDLE_ID" >/dev/null 2>&1 || true
echo "iOS simulator smoke test passed"
