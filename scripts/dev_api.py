"""개발용 API 서버를 명령 하나로 켭니다.   npm run dev:api   (또는 python scripts/dev_api.py)

하는 일
  1) .env 를 읽고, 없는 값은 '개발용'으로 채움 (DEV_LOGIN=1 → 닉네임 로그인, 개발용 비밀 열쇠)
     .env 에 적힌 값이 있으면 그 값이 우선입니다.
  2) 8000번 포트가 이미 쓰이고 있으면 8001, 8002 … 중 빈 포트를 찾음
  3) uvicorn 을 --reload 로 실행 (코드를 고치면 서버가 알아서 다시 켜짐)

끄기: Ctrl+C
"""
import os
import socket
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEV_DEFAULTS = {"DEV_LOGIN": "1", "PG_PROVIDER": "mock"}   # 개발 PC 에서만 쓰는 기본값


def load_env(path):
    """.env 의 KEY=VALUE 를 환경변수로. 이미 있는 환경변수는 그대로 둠"""
    if not path.exists():
        return False
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))
    return True


def port_is_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def pick_port(start):
    for port in range(start, start + 20):
        if port_is_free(port):
            return port
    sys.exit(f"{start}~{start + 19}번 포트가 모두 사용 중이에요. PORT=9000 처럼 다른 번호를 지정해 주세요.")


def refresh_dev_db(path=ROOT / "kokalim.db"):
    """개발용 SQLite 파일(kokalim.db)의 표 구조가 코드(models.py)보다 예전이면 백업해 두고 새로 만들게 함.
    (create_all 은 '없는 표'만 만들고 '없는 칸'은 못 더함. 실제 운영에서는 Alembic 같은 마이그레이션 도구를 씀)"""
    if os.environ.get("DATABASE_URL"):
        return None                                      # 직접 지정한 DB 는 건드리지 않음
    if not path.exists():
        return None
    from backend.app import models  # noqa: F401  (표 정의를 Base 에 등록)
    from backend.app.database import Base
    with sqlite3.connect(path) as con:
        have = {t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")} for t in Base.metadata.tables}
    con.close()
    old = [t for t, table in Base.metadata.tables.items() if have[t] and not set(table.columns.keys()) <= have[t]]
    if not old:
        return None
    backup = path.with_name(f"kokalim.db.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        path.rename(backup)
    except PermissionError:
        sys.exit("kokalim.db 를 다른 서버가 쓰고 있어요. 먼저 켜 둔 개발 서버를 끄고(Ctrl+C) 다시 실행해 주세요.")
    return backup


def main():
    for stream in (sys.stdout, sys.stderr):                      # Windows(cp949)에서 한글·이모지가 깨지지 않게
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    os.chdir(ROOT)                                               # 어느 폴더에서 실행해도 프로젝트 폴더 기준으로
    # 'python scripts/dev_api.py' 로 실행하면 파이썬은 scripts 폴더만 찾아봄 → backend 를 못 찾음.
    # 프로젝트 폴더를 검색 경로에 넣고, 서버 본체(재시작용 하위 프로세스)도 알 수 있게 PYTHONPATH 에도 넣음
    sys.path.insert(0, str(ROOT))
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")]))
    has_env = load_env(ROOT / ".env")
    for key, value in DEV_DEFAULTS.items():
        if not os.environ.get(key):                              # 비어 있거나 없으면 개발용 값
            os.environ[key] = value

    try:
        import uvicorn
    except ImportError:
        sys.exit("uvicorn 이 없어요. 먼저 설치해 주세요:  pip install -r requirements.txt")
    backup = refresh_dev_db()

    wanted = int(os.environ.get("PORT", 8000))
    port = pick_port(wanted)
    base = f"http://127.0.0.1:{port}"
    os.environ.setdefault("BASE_URL", base)                      # 소셜 로그인이 돌아올 주소

    print("─" * 52)
    print(" 콕알림 개발 서버")
    print(f"   고객 화면   {base}")
    print(f"   관리자 화면 {base}/admin")
    print(f"   API 시험    {base}/docs")
    if port != wanted:
        print(f"   ※ {wanted}번 포트를 다른 프로그램이 쓰고 있어서 {port}번으로 켰어요")
    if backup:
        print(f"   ※ 표 구조가 바뀌어서 예전 개발 DB 는 {backup.name} 로 백업하고 새로 만들어요")
    if not has_env:
        print("   ※ .env 가 없어서 개발용 기본값으로 켰어요 (닉네임 로그인, 가상 결제)")
    print("   끄기: Ctrl+C")
    print("─" * 52, flush=True)

    uvicorn.run("backend.app.main:app", app_dir=str(ROOT), host="127.0.0.1", port=port, reload=True,
                reload_dirs=[str(ROOT / "backend"), str(ROOT / "monitor")])


if __name__ == "__main__":
    main()
