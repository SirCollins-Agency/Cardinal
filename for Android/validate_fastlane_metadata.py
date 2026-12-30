#!/usr/bin/env python3
"""Validate Fastlane configuration and Google Play metadata against the repository VERSION.

Run directly or through `bundle exec fastlane verify`. Standard library only so the lightweight
CI checks can call it without Ruby or Android SDK.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ANDROID_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANDROID_DIR.parent
KOTLIN_ROOT = ANDROID_DIR / "kotlin_app"
FASTLANE_ROOT = KOTLIN_ROOT / "fastlane"
METADATA_ROOT = FASTLANE_ROOT / "metadata" / "android"

REQUIRED_LOCALES = ("en-US", "zh-CN", "zh-TW", "ja-JP", "ko-KR")
LIMITS = {
    "title.txt": (1, 30),
    "short_description.txt": (1, 80),
    "full_description.txt": (1, 4000),
}
REQUIRED_LANES = (
    "verify",
    "prepare",
    "test",
    "lint",
    "build_debug",
    "build_release",
    "build_aab",
    "metadata",
    "upload_store",
    "internal",
    "alpha",
    "beta",
    "production",
    "promote",
)


def fail(message: str) -> None:
    print(f"fastlane metadata: {message}", file=sys.stderr)
    raise SystemExit(1)


def read(path: Path) -> str:
    if not path.is_file():
        fail(f"missing {path.relative_to(REPO_ROOT)}")
    return path.read_text(encoding="utf-8")


def version_code(version: str) -> int:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        fail(f"VERSION must be MAJOR.MINOR.PATCH, got {version!r}")
    major, minor, patch = (int(part) for part in match.groups())
    return major * 10000 + minor * 100 + patch


def validate_text_file(path: Path, low: int, high: int, *, single_line: bool) -> str:
    text = read(path)
    cleaned = text.strip()
    if not (low <= len(cleaned) <= high):
        fail(
            f"{path.relative_to(REPO_ROOT)} has {len(cleaned)} characters; "
            f"Google Play allows {low}–{high}"
        )
    if single_line and "\n" in cleaned:
        fail(f"{path.relative_to(REPO_ROOT)} must be a single line")
    if "{0}" in cleaned or "TODO" in cleaned or "TBD" in cleaned:
        fail(f"{path.relative_to(REPO_ROOT)} contains an unfilled placeholder")
    return cleaned


def image_dimensions(path: Path) -> tuple[int, int] | None:
    data = path.read_bytes()[:32]
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data.startswith(b"\xff\xd8"):
        raw = path.read_bytes()
        index = 2
        while index + 9 < len(raw):
            if raw[index] != 0xFF:
                index += 1
                continue
            marker = raw[index + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                height = int.from_bytes(raw[index + 5 : index + 7], "big")
                width = int.from_bytes(raw[index + 7 : index + 9], "big")
                return width, height
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            length = int.from_bytes(raw[index + 2 : index + 4], "big")
            if length < 2:
                break
            index += 2 + length
    return None


def validate_screenshots(locale_dir: Path) -> int:
    directory = locale_dir / "images" / "phoneScreenshots"
    if not directory.is_dir():
        return 0
    files = sorted(path for path in directory.iterdir() if path.is_file())
    if not files:
        return 0
    if len(files) < 2 or len(files) > 8:
        fail(f"{directory.relative_to(REPO_ROOT)} must contain 2–8 phone screenshots")
    for path in files:
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            fail(f"{path.relative_to(REPO_ROOT)} is not a PNG/JPEG screenshot")
        if path.stat().st_size > 8 * 1024 * 1024:
            fail(f"{path.relative_to(REPO_ROOT)} exceeds 8 MB")
        dimensions = image_dimensions(path)
        if not dimensions:
            fail(f"{path.relative_to(REPO_ROOT)} dimensions could not be read")
        width, height = dimensions
        if not (320 <= width <= 3840 and 320 <= height <= 3840):
            fail(f"{path.relative_to(REPO_ROOT)} is {width}x{height}, outside Play's 320–3840 px range")
        if width > height * 2 or height > width * 2:
            fail(f"{path.relative_to(REPO_ROOT)} is {width}x{height}; Play phone screenshots need a portrait/landscape phone ratio")
    return len(files)


def main() -> int:
    version = read(REPO_ROOT / "VERSION").strip()
    code = version_code(version)

    gemfile = read(KOTLIN_ROOT / "Gemfile")
    if 'gem "fastlane"' not in gemfile:
        fail("kotlin_app/Gemfile does not pin fastlane")
    appfile = read(FASTLANE_ROOT / "Appfile")
    if 'package_name("com.origin.cardinal")' not in appfile:
        fail("fastlane/Appfile does not declare package_name com.origin.cardinal")
    fastfile = read(FASTLANE_ROOT / "Fastfile")
    for lane in REQUIRED_LANES:
        if not re.search(rf"^\s*lane :{re.escape(lane)}\b", fastfile, re.MULTILINE):
            fail(f"fastlane/Fastfile is missing lane :{lane}")
    for forbidden in ("AGENT_ANDROID_STORE_PASSWORD =", "PLAY_STORE_SERVICE_ACCOUNT_JSON ="):
        if forbidden in fastfile:
            fail(f"fastlane/Fastfile embeds a credential assignment: {forbidden}")

    english = {}
    screenshot_count = 0
    for locale in REQUIRED_LOCALES:
        locale_dir = METADATA_ROOT / locale
        if not locale_dir.is_dir():
            fail(f"missing Play Store locale {locale}")
        values = {}
        for filename, (low, high) in LIMITS.items():
            values[filename] = validate_text_file(
                locale_dir / filename, low, high, single_line=filename != "full_description.txt"
            )
        changelog = locale_dir / "changelogs" / f"{code}.txt"
        validate_text_file(changelog, 1, 500, single_line=False)
        if locale == "en-US":
            english = values
        else:
            for filename in ("title.txt", "short_description.txt", "full_description.txt"):
                if values[filename] == english.get(filename):
                    fail(f"{locale}/{filename} still equals the English text")
        screenshot_count += validate_screenshots(locale_dir)

    print(
        f"fastlane metadata passed: {len(REQUIRED_LOCALES)} locales, "
        f"changelog for {version} ({code}), {screenshot_count} phone screenshots"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
