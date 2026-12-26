#!/usr/bin/env python3
"""ISO Scalpel command line, run from the source folder.

The implementation lives in :mod:`iso_scalpel.cli`; installed copies get
the same commands as ``iso-scalpel-cli``.
"""

# This file is part of ISO Scalpel.
# Copyright (C) 2025 Jeremy Anderson <info@dcos.net>
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>
# or write to the Free Software Foundation, Inc., 51 Franklin Street,
# Fifth Floor, Boston, MA  02110-1301 USA.

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from iso_scalpel.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
