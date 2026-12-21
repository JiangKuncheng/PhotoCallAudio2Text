"""离线版启动器：启动本地服务并自动打开浏览器。"""
from __future__ import annotations

import sys
import threading
import time
import webbrowser
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import uvicorn

from offline_app import app


def main() -> None:
    port = 8000

    def _open_browser() -> None:
        time.sleep(1.5)
        webbrowser.open(f"http://127.0.0.1:{port}")

    threading.Thread(target=_open_browser, daemon=True).start()
    print(f"通话转写助手（离线版）已启动：http://127.0.0.1:{port}")
    print("手机访问请用 http://<本机IP>:" + str(port) + "（需同一局域网）")
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")


if __name__ == "__main__":
    main()

