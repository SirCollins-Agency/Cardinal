#!/usr/bin/env python3
"""Check that release metadata is derived from the single root VERSION file."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fail(message: str) -> None:
    print(f"version consistency: {message}", file=sys.stderr)
    raise SystemExit(1)


def read(relative: str) -> str:
    path = ROOT / relative
    if not path.is_file():
        fail(f"missing {relative}")
    return path.read_text(encoding="utf-8")


def require(relative: str, needle: str) -> None:
    if needle not in read(relative):
        fail(f"{relative} does not contain {needle!r}")


def main() -> int:
    version = read("VERSION").strip()
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", version)
    if not match:
        fail(f"VERSION must be MAJOR.MINOR.PATCH, got {version!r}")
    major, minor, patch = (int(part) for part in match.groups())
    version_code = major * 10000 + minor * 100 + patch

    require("pyproject.toml", f'version = "{version}"')
    require("pyproject.toml", 'name = "cardinal-agent-workspace"')
    if "Local-first Electron desktop" in read("pyproject.toml"):
        fail("pyproject.toml still carries the upstream desktop description")
    require("src/agent_workspace/__init__.py", f'__version__ = "{version}"')
    require("for Android/cardinal_fabric.py", f'PRODUCT_VERSION = "{version}"')
    require("for Android/cardinal_fabric.py", 'Cardinal-Android/{PRODUCT_VERSION}')
    require("for Android/cardinal_bench.py", f"for Cardinal {version}")
    require("for Android/tests/test_cardinal_native.py", f'"cardinal-core/{version}"')
    require("cardinal-core-rust/Cargo.toml", f'version = "{version}"')
    lock = read("cardinal-core-rust/Cargo.lock")
    if not re.search(
        rf'name = "cardinal-core"\nversion = "{re.escape(version)}"', lock
    ):
        fail("cardinal-core-rust/Cargo.lock does not match VERSION")
    ffi_versions = set(re.findall(r"cardinal-core/(\d+\.\d+\.\d+)", read("cardinal-core-rust/src/ffi.rs")))
    if ffi_versions != {version}:
        fail(f"cardinal-core-rust/src/ffi.rs versions {sorted(ffi_versions)} != {version}")
    gradle = read("for Android/kotlin_app/build.gradle.kts")
    require("for Android/kotlin_app/build.gradle.kts", f"versionCode = {version_code}")
    require("for Android/kotlin_app/build.gradle.kts", f'versionName = "{version}"')
    if gradle.count("versionName") != 1:
        fail("unexpected extra versionName entries in build.gradle.kts")

    workflow = read(".github/workflows/android.yml")
    for needle in ('VERSION="$(tr -d', 'TAG="v$VERSION"', "Cardinal $VERSION", "python scripts/check_version.py"):
        if needle not in workflow:
            fail(f".github/workflows/android.yml missing {needle!r}")

    require("README.md", f"Cardinal%20{version}")
    require("README.md", f"**Cardinal {version}**")
    require("README.zh-CN.md", f"Cardinal%20{version}")
    require("README.zh-CN.md", f"**Cardinal {version}**")
    require("for Android/README.md", f"# Cardinal for Android {version}")
    require("docs/README.md", f"Cardinal {version}")
    require("docs/RELEASE.md", f"Version: `{version}` (`versionCode {version_code}`)")
    require("docs/RELEASE.md", f"versionCode='{version_code}'")
    require("docs/ARCHITECTURE.md", f"Cardinal {version}")
    require("docs/ARCHITECTURE.md", f"`v{version}`")
    require("docs/BENCHMARKS.md", f"release notes for {version}")
    require("schemas/cardinal.cddl", f"-- Cardinal {version}")

    changelog = read("CHANGELOG.md")
    headings = re.findall(r"^## (\d+\.\d+\.\d+)", changelog, re.MULTILINE)
    duplicates = sorted({item for item in headings if headings.count(item) > 1})
    if duplicates:
        fail(f"CHANGELOG.md has duplicate version headings: {', '.join(duplicates)}")
    if headings.count(version) != 1:
        fail(f"CHANGELOG.md must have exactly one {version} heading")
    print(f"version consistency passed: {version} (versionCode {version_code})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
