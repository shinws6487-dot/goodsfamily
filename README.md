# 콕알림 (kokalim)

전 세계 캐릭터 굿즈 공식몰에 좋아하는 캐릭터 굿즈가 들어오면 바로 알려 주고, 원하면 구매대행으로 한국 집까지 받게 해 주는 개인 프로젝트입니다.

실제로 확인해 지켜보는 공식몰은 6곳입니다. 🇯🇵 치이카와 마켓 · 나가노 마켓 · 치이카와 모구모구 혼포 / 🇺🇸 산리오 · 토키도키 · 라인프렌즈(BT21). 산리오 일본·포켓몬센터·팝마트 등 7곳은 JSON-LD 수집기로 준비만 해 두었습니다(가상). 브랜드 12개, 캐릭터 61명 — 목록은 [`monitor/franchises.json`](monitor/franchises.json).

> 가상 서비스로 진행하는 개인 프로젝트입니다. 결제는 가상 PG, 약관은 초안입니다.

- 프로젝트 맥락·원칙·현재 상태: [`CLAUDE.md`](CLAUDE.md)
- 할 일: [`docs/roadmap.md`](docs/roadmap.md)
- 조사 자료: [`docs/research.md`](docs/research.md) · 우려점: [`docs/concerns.md`](docs/concerns.md)
- DB 설계: [`docs/db-design.md`](docs/db-design.md) · 개념 노트(복습용): [`docs/study-notes.md`](docs/study-notes.md)
- 결정 기록: [`docs/decisions.md`](docs/decisions.md) · 출시 체크리스트: [`docs/launch-checklist.md`](docs/launch-checklist.md)

## 개발 환경 만들기 (처음 한 번, 수업 01)
가상환경은 **프로젝트별 작업방**입니다. 다른 프로젝트의 패키지 버전과 섞이지 않게 해 줍니다.
```powershell
python --version                    # Python 3.11 이상인지 확인
python -m venv .venv                # 1) 이 프로젝트 전용 작업방 만들기 (.venv 는 git 에 안 올라감)
.venv\Scripts\activate              # 2) 작업방에 들어가기 → 앞에 (.venv) 가 붙음
pip install -r requirements.txt     # 3) 필요한 도구 설치 (지금은 표준 라이브러리만 써서 설치할 것 없음)
deactivate                          # 5) 작업방에서 나오기
```
- 수업 때처럼 공용 가상환경(`C:\SWS\penv`)을 써도 됩니다. 그때는 `..\penv\Scripts\activate`로 들어갑니다.
- PowerShell에서 `activate`가 "스크립트를 실행할 수 없습니다"로 막히면 실행 정책 때문입니다. 수업 01번의 "PowerShell에서 activate가 안 될 때"를 참고하세요.

## 빠른 시작
```powershell
python -m unittest discover tests -v          # 테스트
cd monitor
Copy-Item config.example.json config.json     # 연락처(contact)·구독자·찜 상품·디스코드 웹후크 수정
python monitor.py --once                      # 실제 공식몰 한 번 확인 (첫 실행은 기준선만 저장)
```
- 알림은 두 종류입니다.
  - **신상품**: 구독자의 `characters`에 해당하는 신상품이 공식몰 사이트맵에 올라오면 알림. `"sanrio:kuromi"`(쿠로미만), `"sanrio:*"`(산리오 전부), `"all"`(전부).
  - **재입고**: 구독자의 `watch`에 넣은 상품 주소(예: `https://www.sanrio.com/products/…`)가 품절에서 재고 있음으로 바뀌면 알림. 주소의 도메인으로 어느 공식몰인지 찾습니다.
- 새 공식몰은 `config.json`의 `stores`에 `url`·`currency`(JPY/USD)·`franchises`를 넣고, 새 브랜드는 `franchises.json`에 캐릭터와 키워드를 넣으면 됩니다. (Shopify 공식몰만 가능)
- `config.json`의 `"contact"`에 연락처가 없으면 실제 공식몰에는 접속하지 않습니다. 공식몰에 보내는 User-Agent에 들어가는 값입니다.
- 공용 디스코드 웹후크는 `.env.example`을 `.env`로 복사해서 `DISCORD_WEBHOOK=`에 적습니다.
화면 프로토타입은 `frontend/prototype.html`을 브라우저로 열면 됩니다(예시 데이터).

## 백엔드 실행 (FastAPI, 수업 21)
```powershell
pip install -r requirements.txt                # 처음 한 번
npm run dev:api                                # 개발 서버 켜기 (끄기: Ctrl+C)
```
- `npm run dev:api` 한 줄이면 됩니다. `.env`가 없어도 개발용 기본값(SQLite, 가상 결제, 닉네임 로그인)으로 켜지고, 8000번 포트를 다른 프로그램이 쓰고 있으면 빈 포트(8001 …)를 찾아 화면에 주소를 알려 줍니다. 코드를 고치면 서버가 알아서 다시 켜집니다.
- npm 은 '실행 버튼' 역할만 합니다(`package.json` → `scripts/dev_api.py`). Node 패키지는 설치하지 않으니 `npm install`은 필요 없습니다. npm 없이 `python scripts/dev_api.py`로 켜도 같습니다.
- 테스트: `npm test` (= `python -m unittest discover tests`)
- 비밀값이나 디스코드·텔레그램 설정이 필요하면 `Copy-Item .env.example .env` 후 값을 채웁니다. `.env`에 적힌 값이 개발용 기본값보다 우선합니다.
- `http://127.0.0.1:8000` 고객 화면(로그인 → 구독·찜·구매대행 신청·가상 결제), `/admin` 관리자 화면, `/docs` API 시험
- 감시 워커(다른 창에서): `python -m backend.app.worker --once` — `.env` 의 `MONITOR_CONTACT`가 있어야 실제 공식몰에 접속
- 텔레그램 봇: `.env` 에 `TELEGRAM_BOT_TOKEN` 을 넣고 `python -m backend.app.telegram_bot`
- 배포: `docker compose up -d --build` (PostgreSQL 포함) — [`docs/launch-checklist.md`](docs/launch-checklist.md)

### 알림 받는 곳 (화면의 '알림 받는 곳' 카드)
| 채널 | 필요한 것 |
|---|---|
| 텔레그램 | `.env` 에 `TELEGRAM_BOT_TOKEN`·`TELEGRAM_BOT_USERNAME` → 봇 실행 → 화면에서 '연결하기' |
| 디스코드 | 화면에 디스코드 채널 웹후크 주소 붙여넣기 |
| 웹 푸시 | 없음 (개발 모드는 열쇠 자동 생성). 크롬·엣지에서 '이 브라우저에서 받기' → 알림 허용 |
| 카카오 알림톡 | 기본은 **가상 발송**(콘솔에 출력). 실제 발송은 사업자·카카오톡 채널·템플릿 심사 후 `KAKAO_PROVIDER=solapi` |

### AI 상품 도우미 (Claude API)
열쇠가 없어도 규칙 기반으로 동작합니다. AI 로 쓰려면:
```powershell
ant auth login          # Claude Console 브라우저 로그인 (또는 .env 에 ANTHROPIC_API_KEY=)
```
그리고 `.env` 에 `AI_ENABLED=1`. 상품마다 Claude API 를 부르므로 사용량만큼 요금이 나옵니다(워커는 한 회차 10개까지, 사람마다 10분 30회까지).
- 기능: 새 상품의 한국어 이름·한 줄 소개, 캐릭터 보충, 구매대행 '✨ AI로 채우기', '말로 구독하기', '💬 굿즈 도우미'

## Claude Code로 이어서 작업하기
`START_HERE.md`를 보세요.
