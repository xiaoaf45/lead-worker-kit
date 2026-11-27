#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LWK 跨平台命令行启动入口（无需 pip install，自动定位母仓根目录）。"""

from __future__ import annotations

import sys
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
if str(KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(KIT_ROOT))

from lwk.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
