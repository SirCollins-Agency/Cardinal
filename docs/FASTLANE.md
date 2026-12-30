# Fastlane release automation

Cardinal uses Fastlane for reproducible local Android checks, signed App Bundle builds, Google Play
listing metadata and **manually triggered** Play track uploads. GitHub Releases remain the primary,
automatic installation channel (`Cardinal-android.apk` on `v<VERSION>`); Fastlane never replaces or
reorders that pipeline and never uploads to Google Play on a push.

Fastlane lives inside the Gradle project at `for Android/kotlin_app/fastlane/`:

- `Fastfile` — lanes, signing helpers and conservative Play uploads
- `Appfile` — `com.origin.cardinal` and optional service-account key path
- `../Gemfile` — Fastlane pinned to `2.243.1`
- `metadata/android/<locale>/` — Play Store listing text and version changelogs
- `for Android/validate_fastlane_metadata.py` — stdlib validator run in CI and by `fastlane verify`

## Lanes

| Lane | What it does |
|---|---|
| `verify` | Runs `scripts/check_version.py`, `build_release.py --check` and the Play metadata validator. No SDK or secrets needed. |
| `prepare` | Downloads and verifies pinned Android build inputs without Gradle. |
| `test` | Runs `./gradlew testDebugUnitTest`. |
| `lint` | Runs `./gradlew lintDebug`. |
| `build_debug` | Builds `assembleDebug` and copies the APK to `dist/Cardinal-android-debug.apk`. |
| `build_release` | Runs `for Android/build_release.py --signed` (same signing and 16 KB page checks as CI). |
| `build_aab` | Runs `./gradlew bundleRelease` with release signing, copies to `dist/Cardinal-android-release.aab`. |
| `metadata` | Uploads only Play listing text and the `<versionCode>` changelog (no APK/AAB, images or screenshots). Supports `validate_only:true`. |
| `upload_store` | Uploads an existing release AAB to a chosen track. Options: `track:`, `release_status:`, `rollout:`, `aab:`, `skip_metadata:`. |
| `internal` / `alpha` / `beta` / `production` | Build the signed AAB (unless `skip_build:true`) and upload it to that Play track. |
| `promote` | Promotes an existing Play release between tracks (`from:`, `to:`, `release_status:`, `version_code:`). No rebuild. |

Track mapping: `internal` is internal testing, `alpha` is closed testing, `beta` is open testing and
`production` is production. `release_status` is one of `draft`, `in_progress`, `completed` or
`halted`. Staged production rollout uses `rollout:` (for example `rollout:0.1`) together with an
appropriate status.

## Local setup

Requirements: Ruby/Bundler, JDK 17, Python 3.12.10 with `uv`, Android SDK 36, build-tools 35.0.0,
NDK 27.3.13750724, CMake 3.22.1 and both Rust Android targets, as described in
[RELEASE.md](RELEASE.md).

```bash
cd "for Android/kotlin_app"
bundle config set --local path vendor/bundle
bundle install
bundle exec fastlane verify
```

Then build with the existing pinned toolchain:

```bash
uv sync --frozen --python 3.12.10
uv run --frozen python "for Android/build_release.py" --prepare-only
export AGENT_WORKSPACE_BUILD_PYTHON="$(uv run --frozen python -c 'import sys; print(sys.executable)')"
cd "for Android/kotlin_app"
bundle exec fastlane test
bundle exec fastlane build_debug
bundle exec fastlane build_aab
```

`build_aab` accepts either the four path/password signing variables used by the APK build:

```bash
export AGENT_ANDROID_KEYSTORE=/absolute/path/release.jks
export AGENT_ANDROID_KEY_ALIAS=cardinal
export AGENT_ANDROID_STORE_PASSWORD=...
export AGENT_ANDROID_KEY_PASSWORD=...
```

or `AGENT_ANDROID_KEYSTORE_BASE64` (base64 of the keystore) plus the alias and passwords; the lane
writes the decoded keystore to a private temporary directory, builds, and deletes it afterwards.
Signing credentials are never committed and never passed on the Gradle command line.

## Google Play setup (one time)

1. Create or use a Google Play Console app for package `com.origin.cardinal`.
2. In Google Cloud Console, enable the Google Play Android Developer API and create a service
   account. Grant it access to the app in Play Console → Users and permissions (release permissions
   for the tracks you intend to update).
3. Store the service-account JSON as the GitHub repository secret
   `PLAY_STORE_SERVICE_ACCOUNT_JSON` (raw JSON content). Do **not** commit the key or put it in
   `Appfile`.
4. Keep Fastlane's default metadata path (`fastlane/metadata/android`) and fill any missing
   locale or screenshot assets before enabling them. Screenshots are intentionally not uploaded by
   default (`skip_upload_images`/`skip_upload_screenshots`) until curated 2–8 phone captures per
   locale pass `validate_fastlane_metadata.py` (PNG/JPEG, 320–3840 px, phone aspect ratio).

For local uploads, either set `PLAY_STORE_JSON_KEY_FILE` to the JSON key path (preferred; the file
must stay outside the repository and readable only by you) or `PLAY_STORE_SERVICE_ACCOUNT_JSON` to
the JSON content:

```bash
export PLAY_STORE_JSON_KEY_FILE="$HOME/.config/cardinal/play-service-account.json"
bundle exec fastlane metadata validate_only:true
bundle exec fastlane internal release_status:draft
bundle exec fastlane production release_status:in_progress rollout:0.1 skip_build:true
bundle exec fastlane promote from:internal to:production release_status:draft
```

## GitHub Actions

`checks` validates the Fastlane file layout, Ruby syntax and Play metadata on every relevant push
and pull request. A separate `fastlane` job installs the pinned gem bundle and runs
`bundle exec fastlane verify` so the DSL and release checks are exercised, not just grepped.

Google Play uploads are **workflow_dispatch only**:

- choose `play_track` (`none`, `internal`, `beta` or `production`) and `play_release_status`
  (`draft`, `in_progress` or `completed`);
- `android` builds the signed AAB with `bundle exec fastlane build_aab` using the existing
  `AGENT_ANDROID_*` signing secrets and uploads it as `android-play-bundle`;
- `play` downloads that artifact, writes `PLAY_STORE_SERVICE_ACCOUNT_JSON` to a mode-0600
  temporary file under `RUNNER_TEMP`, runs `bundle exec fastlane upload_store ...`, and deletes
  the temp file on exit.

If the Play secret or signing secrets are missing, the upload job/lane fails with an explicit error;
it never falls back to an unsigned or debug-signed store upload. Normal pushes still publish the
GitHub Release `v<VERSION>` with `Cardinal-android.apk` exactly as before, with no Play credentials
required.

## Versioning and metadata rules

- `VERSION` at the repository root remains the single source of truth. Gradle `versionName` /
  `versionCode`, Git tag `v<VERSION>`, README badge, release notes and the Fastlane changelog file
  `metadata/android/<locale>/changelogs/<versionCode>.txt` must match it.
- Run `bundle exec fastlane verify` after changing `VERSION` or Play listing text. Play limits
  enforced by the validator: title 1–30 chars, short description 1–80, full description 1–4000,
  changelog 1–500; non-English locales must not copy the English text verbatim.
- Store text describes real, shipped behavior only. Device performance remains unclaimed in store
  copy unless documented in [BENCHMARKS.md](BENCHMARKS.md).
