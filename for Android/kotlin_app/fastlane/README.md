fastlane documentation
----

# Installation

Make sure you have the latest version of the Xcode command line tools installed:

```sh
xcode-select --install
```

For _fastlane_ installation instructions, see [Installing _fastlane_](https://docs.fastlane.tools/#installing-fastlane)

# Available Actions

## Android

### android verify

```sh
[bundle exec] fastlane android verify
```

Validate version metadata, Fastlane configuration and Play Store listing text

### android prepare

```sh
[bundle exec] fastlane android prepare
```

Verify and download pinned Android build inputs without running Gradle

### android clean

```sh
[bundle exec] fastlane android clean
```

Clean Gradle build outputs

### android test

```sh
[bundle exec] fastlane android test
```

Run Android JVM unit tests

### android lint

```sh
[bundle exec] fastlane android lint
```

Run Android lint on the debug variant

### android build_debug

```sh
[bundle exec] fastlane android build_debug
```

Build the debug APK and copy it to dist/Cardinal-android-debug.apk

### android build_release

```sh
[bundle exec] fastlane android build_release
```

Build the signed release APK through build_release.py --signed

### android build_aab

```sh
[bundle exec] fastlane android build_aab
```

Build the signed release Android App Bundle (AAB) for Google Play

### android metadata

```sh
[bundle exec] fastlane android metadata
```

Upload Play Store listing text and changelog only (no APK/AAB)

### android upload_store

```sh
[bundle exec] fastlane android upload_store
```

Upload an existing release AAB to Google Play (track:, release_status:, rollout:, aab:, skip_metadata:)

### android internal

```sh
[bundle exec] fastlane android internal
```

Build the signed AAB and upload it to the internal testing track

### android alpha

```sh
[bundle exec] fastlane android alpha
```

Build the signed AAB and upload it to the alpha (closed testing) track

### android beta

```sh
[bundle exec] fastlane android beta
```

Build the signed AAB and upload it to the beta (open testing) track

### android production

```sh
[bundle exec] fastlane android production
```

Build the signed AAB and upload it to production (pass rollout:0.1 for a staged rollout)

### android promote

```sh
[bundle exec] fastlane android promote
```

Promote an existing Play release between tracks without rebuilding

----

This README.md is auto-generated and will be re-generated every time [_fastlane_](https://fastlane.tools) is run.

More information about _fastlane_ can be found on [fastlane.tools](https://fastlane.tools).

The documentation of _fastlane_ can be found on [docs.fastlane.tools](https://docs.fastlane.tools).
