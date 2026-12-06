#!/usr/bin/env python3
"""Fixes a bug in buildozer's android target (targets/android.py, _android_list_build_tools_versions()):

buildozer installs the highest build-tools version listed by `sdkmanager --list`, preview ones
included. A preview package is named like `build-tools;38.0.0-rc1`, but buildozer keeps it as a
`packaging.version.Version`, whose string form drops the dash (`38.0.0rc1`). sdkmanager has no
such package, so nothing is installed and the build stops:
    Warning: Failed to find package build-tools;38.0.0rc1
    # Aidl not found, please install it.

Preview versions are skipped: the latest stable build-tools are installed.
Usage: patch_buildozer_build_tools.py [path/to/buildozer/targets/android.py]
"""
import re
import sys

PATTERN = re.compile(r"^(?P<indent>[ \t]+)build_tools_versions\.append\(parse\(version\)\)[ \t]*$", re.MULTILINE)
MARKER = 'is_prerelease'


def replacement(match: re.Match) -> str:
    indent = match.group('indent')
    return (
        f"{indent}parsed = parse(version)\n"
        f"{indent}if parsed.{MARKER}:  # e.g. 38.0.0-rc1: str() gives 38.0.0rc1, unknown to sdkmanager\n"
        f"{indent}    continue\n"
        f"{indent}build_tools_versions.append(parsed)"
    )


def main():
    if len(sys.argv) > 1:
        path = sys.argv[1]
    else:
        import buildozer.targets.android as android_module
        path = android_module.__file__

    with open(path) as f:
        content = f.read()

    if MARKER in content:
        print(f"{path} already patched")
        return

    content, count = PATTERN.subn(replacement, content)
    if count != 1:
        sys.exit(f"{path}: build-tools listing not found, buildozer changed: review the patch")

    with open(path, 'w') as f:
        f.write(content)
    print(f"{path} patched: preview build-tools are skipped")


if __name__ == '__main__':
    main()
