#!/usr/bin/env bash
# Runs inside the emulator: installs the APK, launches it, captures screenshot/logcat, fails on crash.
set -u
APK_PATH="$1"
OUT="${RUNNER_TEMP:-/tmp}"
LOG="$OUT/tlum_android_smoke.log"
: >"$LOG"

# Let the system UI settle and keep ANR dialogs of system apps out of screenshots;
# real app crashes are still detected through logcat.
adb shell settings put global hide_error_dialogs 1
# Fullscreen apps trigger the "Viewing full screen" tutorial dialog, which covers the screenshot.
adb shell settings put secure immersive_mode_confirmations confirmed
sleep 30

if ! adb install -r "$APK_PATH" 2>&1 | tee "$LOG" | grep -q '^Success'; then
  echo "::error::APK installation failed (ABI mismatch?). Emulator ABIs: $(adb shell getprop ro.product.cpu.abilist | tr -d '\r')" >&2
  cat "$LOG" >&2
  exit 1
fi
adb logcat -c
# Start the activity directly so the test does not depend on the (slow) system launcher.
adb shell am start -W -n com.tercad.tlum/org.kivy.android.PythonActivity

capture() {
  adb shell screencap -p /sdcard/"$1".png
  adb pull /sdcard/"$1".png "$OUT/$1.png"
}

# The emulator (with ARM translation) is slow: the boot screen can stay for a while after launch.
sleep 55
capture tlum_android_smoke

adb logcat -d -t 3000 >"$LOG"
cat "$LOG"

if grep -nEi 'FATAL EXCEPTION|Fatal signal|AndroidRuntime.*FATAL|Application crashed|APP CRASHED|Fatal Python error|Traceback \(most recent call last\)' "$LOG"; then
  echo "::error::Android app crashed during emulator smoke test" >&2
  exit 1
fi

APP_PID=$(adb shell pidof com.tercad.tlum 2>/dev/null | tr -d '\r')
if [ -z "$APP_PID" ]; then
  echo "::error::Android app process is not running after launch" >&2
  exit 1
fi

sleep 5
capture tlum_android_smoke_5s

echo "Android emulator smoke test passed"
