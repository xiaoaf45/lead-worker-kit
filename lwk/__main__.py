"""`python -m lwk` 的入口，等价于安装出来的 `lwk` 命令（定位工作区时当前目录优先）。"""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
