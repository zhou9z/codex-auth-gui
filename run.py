"""源码运行入口：python run.py（也用于开机自启动命令）。"""

import sys

from app.main import main

if __name__ == "__main__":
    sys.exit(main())
