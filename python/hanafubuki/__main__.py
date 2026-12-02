"""支持 `python -m hanafubuki` 方式运行"""

import sys

from hanafubuki.cli import main

if __name__ == "__main__":
    sys.exit(main())
