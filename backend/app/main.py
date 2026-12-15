"""FastAPI 시작점 (수업 21: main.py).

  uvicorn backend.app.main:app --reload
  → http://127.0.0.1:8000          고객 화면 (frontend/prototype.html)
  → http://127.0.0.1:8000/admin    관리자 화면 (frontend/admin.html)
  → http://127.0.0.1:8000/docs     API 시험 (Swagger)
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import auth, routes, routes_admin, routes_ai, routes_orders
from .database import Base, SessionLocal, engine
from .seed import seed
from .settings import ROOT, settings

FRONTEND = ROOT / "frontend"


def init_db():
    """표가 없으면 만들고(create_all) 기본 데이터를 넣습니다.
    (배포 후 표 구조를 바꿀 때는 Alembic 같은 '마이그레이션' 도구로 바꾸는 것이 안전 — 4단계 메모)"""
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)


@asynccontextmanager
async def lifespan(app):
    init_db()                                   # 서버가 켜질 때 한 번
    yield


app = FastAPI(title="콕알림 API", version="0.2.0", lifespan=lifespan,
              description="전 세계 캐릭터 굿즈 공식몰 입고 알림 + 구매대행")
app.include_router(routes.router)
app.include_router(auth.router)
app.include_router(routes_orders.router)
app.include_router(routes_admin.router)
app.include_router(routes_ai.router)

settings.upload_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.upload_dir), name="uploads")
app.mount("/icons", StaticFiles(directory=FRONTEND / "icons"), name="icons")      # 앱 아이콘 (scripts/make_icons.py)


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)   # HEAD: 서버가 살아 있는지 보는 도구용
def home():
    return FileResponse(FRONTEND / "prototype.html")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """웹 푸시를 받는 서비스 워커. 사이트 전체(/)를 맡으려면 맨 위 주소에서 내려줘야 함"""
    return FileResponse(FRONTEND / "sw.js", media_type="application/javascript",
                        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    """홈 화면 앱(PWA) 설명서: 이름·아이콘·색. 아이폰은 홈 화면에 추가해야 웹 푸시를 받을 수 있음"""
    return FileResponse(FRONTEND / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/admin", include_in_schema=False)
def admin_page():
    return FileResponse(FRONTEND / "admin.html")


@app.get("/legal/{name}", include_in_schema=False)
def legal(name: str):
    page = {"terms": "terms.html", "privacy": "privacy.html"}.get(name)
    return FileResponse(FRONTEND / page) if page else FileResponse(FRONTEND / "prototype.html")
