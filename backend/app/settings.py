"""설정값 모음. 비밀값은 프로젝트 폴더의 .env 에서 읽습니다(.env 는 git 에 올라가지 않음).

비유: 가게 열쇠 꾸러미. 코드에는 '어느 열쇠를 쓰는지'만 적고, 진짜 열쇠(.env)는 따로 보관합니다.
"""
import os
from dataclasses import dataclass, field
from datetime import timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # 프로젝트 폴더 (goodsfamily/)
# 조용한 시간·오늘 날짜는 항상 한국 시간으로. 서버 컴퓨터의 시간대를 믿으면 Docker(UTC)에서 9시간 어긋남
KST = timezone(timedelta(hours=9))


def load_env(path=ROOT / ".env"):
    """.env 의 KEY=VALUE 줄을 환경변수로 읽습니다. 이미 있는 환경변수는 덮어쓰지 않습니다."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


load_env()


def env(name, default=""):
    return os.environ.get(name, default)


DEV_SECRET = "dev-only-secret-change-me"   # 개발 PC 전용. 배포 모드에서는 쓰면 서버가 켜지지 않음


@dataclass
class Settings:
    # DB: 개발은 SQLite 파일, 배포는 PostgreSQL (예: postgresql+psycopg://kokalim:비번@db:5432/kokalim)
    database_url: str = env("DATABASE_URL", f"sqlite:///{(ROOT / 'kokalim.db').as_posix()}")
    # 로그인 토큰 서명·개인정보 암호화에 쓰는 비밀 열쇠. 배포 때는 반드시 .env 에 긴 무작위 값으로!
    secret_key: str = env("SECRET_KEY")
    data_key: str = env("DATA_KEY", "")                       # 개인정보 암호화 열쇠 (없으면 SECRET_KEY 에서 만듦)
    # 개발용 닉네임 로그인 (누구나 관리자로 들어올 수 있으므로 기본은 꺼짐. 개발 PC 의 .env 에서만 DEV_LOGIN=1)
    dev_login: bool = env("DEV_LOGIN", "0") == "1"
    admin_emails: list = field(default_factory=lambda: [e for e in env("ADMIN_EMAILS").split(",") if e])
    base_url: str = env("BASE_URL", "http://127.0.0.1:8000")  # OAuth 로그인 후 돌아올 주소의 앞부분
    # 소셜 로그인 (카카오·구글 개발자 콘솔에서 발급)
    kakao_client_id: str = env("KAKAO_CLIENT_ID")
    kakao_client_secret: str = env("KAKAO_CLIENT_SECRET")
    google_client_id: str = env("GOOGLE_CLIENT_ID")
    google_client_secret: str = env("GOOGLE_CLIENT_SECRET")
    # 감시 워커: 공식몰 User-Agent 에 넣을 연락처 (없으면 실제 공식몰에 접속하지 않음)
    monitor_contact: str = env("MONITOR_CONTACT")
    # 알림
    telegram_token: str = env("TELEGRAM_BOT_TOKEN")
    telegram_bot_username: str = env("TELEGRAM_BOT_USERNAME")   # 예: kokalim_bot (웹에서 '텔레그램 연결' 링크용)
    discord_webhook: str = env("DISCORD_WEBHOOK")
    # 웹 푸시 (VAPID 열쇠). 없으면 개발 모드에서 vapid_private.pem 을 자동으로 만듦
    vapid_private_key_file: str = env("VAPID_PRIVATE_KEY_FILE")
    vapid_subject: str = env("VAPID_SUBJECT", "mailto:admin@kokalim.example")   # 푸시 서비스에 알리는 운영자 연락처
    # 카카오 알림톡: mock(가상, 콘솔에 출력) / solapi (비즈메시지 대행사 — 사업자·채널·템플릿 승인 필요)
    kakao_provider: str = env("KAKAO_PROVIDER", "mock")
    solapi_api_key: str = env("SOLAPI_API_KEY")
    solapi_api_secret: str = env("SOLAPI_API_SECRET")
    kakao_pf_id: str = env("KAKAO_PF_ID")                     # 카카오톡 채널 ID
    kakao_template_id: str = env("KAKAO_TEMPLATE_ID")         # 승인받은 알림톡 템플릿
    kakao_sender: str = env("KAKAO_SENDER")                   # 발신 번호 (문자 대체 발송용)
    # AI (Claude API). 열쇠는 ANTHROPIC_API_KEY 또는 'ant auth login'. AI_ENABLED=1 이면 사용, 0 이면 규칙만
    ai_enabled: bool = env("AI_ENABLED", "1" if env("ANTHROPIC_API_KEY") else "0") == "1"
    ai_model: str = env("AI_MODEL", "claude-opus-5-5")
    # 구매대행
    juso_api_key: str = env("JUSO_ENG_API_KEY")               # 행정안전부 도로명주소 영문 API 승인키
    live_exchange: bool = env("LIVE_EXCHANGE", "0") == "1"    # 1 이면 실시간 환율 API 사용
    pg_provider: str = env("PG_PROVIDER", "mock")             # mock(가상 결제) / toss
    toss_secret_key: str = env("TOSS_SECRET_KEY")
    toss_client_key: str = env("TOSS_CLIENT_KEY")
    upload_dir: Path = ROOT / env("UPLOAD_DIR", "uploads")    # 검수 사진 저장 폴더

    def __post_init__(self):
        """비밀 열쇠가 없으면: 개발 모드(DEV_LOGIN=1)에서만 개발용 열쇠를 쓰고, 그 밖에는 서버를 켜지 않습니다.
        (모두가 아는 기본 열쇠로 배포하면 누구나 로그인 토큰을 위조할 수 있으므로 '안전하게 멈춤')"""
        if not self.secret_key or self.secret_key == DEV_SECRET:
            if not self.dev_login:
                raise RuntimeError(".env 에 SECRET_KEY 를 넣어 주세요 (배포 모드에서는 필수). "
                                   'python -c "import secrets; print(secrets.token_urlsafe(48))"')
            self.secret_key = DEV_SECRET
        if not self.data_key and not self.dev_login:
            raise RuntimeError(".env 에 DATA_KEY(개인정보 암호화 열쇠)를 넣어 주세요 (배포 모드에서는 필수)")


settings = Settings()
