# Release and verification

## Artifacts

- Package ID: `com.origin.cardinal`
- Version: `2.5.0` (`versionCode 20500`)
- Asset name: `Cardinal-android.apk`
- Stable download URL:
  `https://github.com/SirCollins-Agency/Cardinal/releases/latest/download/Cardinal-android.apk`
- Minimum Android: 8.0 (API 26)
- ABIs: `arm64-v8a`, `x86_64`
- Signing: Cardinal's own release key (not upstream Agent Workspace). Cardinal 2.5.0 keeps the
  package and signing identity of Cardinal 1.0.0, so it upgrades earlier Cardinal releases in
  place, and installs side by side with upstream builds. When the release signing secrets are not
  configured, main-branch CI publishes a verified debug-signed fallback APK for manual
  installation; configure all four secrets below to publish a signed release. The in-app updater
  requires a matching release signature, so a debug-signed fallback will not be offered as an
  in-app update.

## CI flow (`.github/workflows/android.yml`)

Pushes and pull requests to paths under `for Android/**`, `cardinal-core-rust/**`, `docs/**`,
`schemas/**`, `Cardinal Brand Kit/**`, `NOTICE`, `README*`, `CHANGELOG.md`, `pyproject.toml`,
`uv.lock` run:

1. `checks` — Python compile check, JS parse check, web localization checks
   (`tests/web_i18n.test.cjs`), official skill-pack validation, Python Cardinal tests
   (`test_cardinal_*.py`, including context-recovery, lifecycle, identity and scene-manager tests).
2. `rust` — `cargo test` including cross-language golden vectors and FFI tests.
3. `android` — installs Rust Android targets, Android SDK 36 / build-tools 35.0.0 / NDK
   27.3.13750724 / CMake 3.22.1, prepares pinned llama.cpp and OpenCL assets, builds the debug APK
   (CMake builds `libcardinal_core.so` per ABI), verifies both ABI libraries are inside the APK,
   and runs Kotlin JVM unit tests.

On main pushes and `workflow_dispatch`, the workflow also runs:

4. `android` — when all four signing secrets are configured, imports the keystore into a temporary
   file and runs `for Android/build_release.py --signed` (Gradle `assembleRelease` with the
   external signing config); otherwise it keeps the debug-signed APK as the published fallback.
   `workflow_dispatch` with `signed_release=true` requires the signed release and fails if the
   secrets are missing.
5. `fastlane` — validates the Fastlane DSL, version metadata and Play listing text without secrets.
6. `release` — downloads the `android-build` artifact, selects the release APK if present else the
   debug APK, verifies it with `apksigner verify --verbose --print-certs`, computes SHA-256 and
   byte size, and creates or updates GitHub Release `v2.5.0` with `Cardinal-android.apk` and notes
   containing the build kind, signer, digest and size. The version, tag, title and notes are
   derived from the repository root `VERSION` file; `scripts/check_version.py` verifies that all
   release metadata matches it. The release job runs automatically for every relevant main-branch
   push, so the README's `releases/latest/download/Cardinal-android.apk` link resolves to the latest
   build.

Optional manual Google Play upload (`workflow_dispatch` with `play_track` = `internal`/`beta`/`production`
and `play_release_status` = `draft`/`in_progress`/`completed`): the Android job builds a signed AAB
with Fastlane (`bundle exec fastlane build_aab`) when the release signing secrets are configured,
and the separate `play` job uploads it only when the `PLAY_STORE_SERVICE_ACCOUNT_JSON` secret is
present. Pushes never upload to Google Play. See [FASTLANE.md](FASTLANE.md).

Optional repository secrets for a signed release (never committed):

- `AGENT_ANDROID_KEYSTORE_BASE64` — base64 of the PKCS#12/JKS release keystore
- `AGENT_ANDROID_KEY_ALIAS`
- `AGENT_ANDROID_STORE_PASSWORD`
- `AGENT_ANDROID_KEY_PASSWORD`

## Local build prerequisites

JDK 17, Python 3.12.10, `uv`, Android SDK 36, build-tools 35.0.0, NDK 27.3.13750724, CMake 3.22.1,
Rust toolchain with both `aarch64-linux-android` and `x86_64-linux-android` targets installed.

```bash
uv sync --frozen --python 3.12.10
uv run python "for Android/build_release.py" --prepare-only
export AGENT_WORKSPACE_BUILD_PYTHON="$(uv run python -c 'import sys; print(sys.executable)')"
cd "for Android/kotlin_app"
./gradlew assembleDebug
./gradlew testDebugUnitTest
```

Signed build (all four `AGENT_ANDROID_*` env vars set):

```bash
uv run python "for Android/build_release.py" --signed
```

A keystore does not belong in this repository. Rotate passwords if a build host is ever
suspected of leaking them.

## Verifying a downloaded APK

```bash
curl -L -o Cardinal-android.apk \
  https://github.com/SirCollins-Agency/Cardinal/releases/latest/download/Cardinal-android.apk
sha256sum Cardinal-android.apk
# Compare with the SHA-256 in the release notes and GitHub asset digest.
apksigner verify --verbose --print-certs Cardinal-android.apk
aapt dump badging Cardinal-android.apk | head
unzip -l Cardinal-android.apk | grep -E 'lib/(arm64-v8a|x86_64)/libcardinal_core.so'
```

Expected facts to verify:

- `package: name='com.origin.cardinal'`, `versionCode='20500'`, `versionName='2.5.0'`
- certificate is Cardinal's release key for a signed release, or the documented debug-signed
  fallback signer when the release notes say `Build: debug-signed fallback`
- both `lib/arm64-v8a/libcardinal_core.so` and `lib/x86_64/libcardinal_core.so` are present
- SHA-256 matches release notes

## Status honesty

If a release run fails or the asset is absent, the README button will not resolve to a working APK
until the workflow is fixed. Do not report an APK as published until the CI log shows successful
`apksigner verify` and the release asset exists, and do not describe a debug-signed fallback as a
signed release. Device benchmarks remain explicitly unclaimed; see [BENCHMARKS.md](BENCHMARKS.md).
