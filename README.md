# 콕알림 (kokalim)

해외 공식몰에 좋아하는 캐릭터 굿즈가 들어오면 바로 알려 주고, 원하면 구매대행으로 한국 집까지 받게 해 주는 개인 프로젝트입니다. 첫 대상은 치이카와(먼작귀) 굿즈입니다.

- 프로젝트 맥락·원칙·현재 상태: [`CLAUDE.md`](CLAUDE.md)
- 할 일: [`docs/roadmap.md`](docs/roadmap.md)
- 조사 자료: [`docs/research.md`](docs/research.md) · 우려점: [`docs/concerns.md`](docs/concerns.md)
- DB 설계: [`docs/db-design.md`](docs/db-design.md) · 개념 노트(복습용): [`docs/study-notes.md`](docs/study-notes.md)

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
  - **신상품**: 구독자의 `characters`(예: `"usagi"`)에 해당하는 캐릭터 신상품이 공식몰 사이트맵에 올라오면 알림.
  - **재입고**: 구독자의 `watch`에 넣은 상품 주소(예: `https://chiikawamarket.jp/products/4589468448334`)가 품절에서 재고 있음으로 바뀌면 알림.
- `config.json`의 `"contact"`에 연락처가 없으면 실제 공식몰에는 접속하지 않습니다. 공식몰에 보내는 User-Agent에 들어가는 값입니다.
- 공용 디스코드 웹후크는 `.env.example`을 `.env`로 복사해서 `DISCORD_WEBHOOK=`에 적습니다.
화면 프로토타입은 `frontend/prototype.html`을 브라우저로 열면 됩니다.

## Claude Code로 이어서 작업하기
`START_HERE.md`를 보세요.
