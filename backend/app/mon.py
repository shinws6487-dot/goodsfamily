"""감시기(monitor/monitor.py)를 백엔드에서 불러 쓰기 위한 연결 파일.
monitor 폴더는 패키지가 아니라 '스크립트 폴더'라서, 파이썬이 찾을 수 있게 경로를 알려 줍니다."""
import sys

from .settings import ROOT

if str(ROOT / "monitor") not in sys.path:
    sys.path.insert(0, str(ROOT / "monitor"))

import monitor  # noqa: E402,F401
