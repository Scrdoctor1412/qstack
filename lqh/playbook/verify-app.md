# Verify a device check

Read `.qstack/knowledge/` and the device check in the contract.

1. **Launch** — Use an approved test device and fixture data. Calculate a SHA-256 digest of the artifact actually installed. For Android use the test APK and its intended package. For Flutter record the APK, app bundle or packaged build from the tested configuration.
2. **Doctor** — Confirm the device and build with `adb devices` or `flutter devices` and the platform package tools. Record versions and the test environment. Confirm the declared upload isolation before starting.
3. **Drive** — Follow the contract's steps and compare the observed result with its expectation. Use `adb logcat` for Android or Flutter integration-test output where applicable. Record the command, relevant output and any gaps.
4. **Evidence** — Place sanitized logs and the observed result in a dedicated directory. Include the build digest and the device or emulator version.
5. **Cleanup** — Record whether anything uploaded, how uploads were blocked and which fixture data or artifacts you removed from the device. Once complete, run `lqh device-result TASK NAME --artifact DIR --build-hash SHA256 --cleanup-confirmed`. The CLI verifies artifact integrity. The reviewer verifies what the artifact shows.
