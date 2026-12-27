#!/usr/bin/env python3
#
# Copyright (c) 2026 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#

"""Upgrade the packages in uv.lock, including indirect dependencies, which
Dependabot doesn't update.

Only consider versions released at least a week ago, giving time for bad
releases to be found, but don't downgrade packages already newer than that.
"""


import datetime
import pathlib
import subprocess
import tomllib


def main() -> None:
    cutoff = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=7)

    args = ['--exclude-newer', cutoff.isoformat()]
    for package in tomllib.loads(pathlib.Path('uv.lock').read_text())['package']:
        files = package.get('wheels', [])
        if 'sdist' in package:
            files = files + [package['sdist']]
        times = [datetime.datetime.fromisoformat(file['upload-time']) for file in files if 'upload-time' in file]
        if times and max(times) > cutoff:
            newest = max(times) + datetime.timedelta(seconds=1)
            args += ['--exclude-newer-package', f'{package["name"]}={newest.isoformat()}']

    subprocess.check_call(['uv', 'lock', '--upgrade', *args])

    # Remove the cutoffs from uv.lock, as otherwise `uv sync --locked` rejects it
    subprocess.check_call(['uv', 'lock', '--quiet'])


if __name__ == '__main__':
    main()
