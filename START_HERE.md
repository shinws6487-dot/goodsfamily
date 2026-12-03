# Claude Code로 이어서 작업하는 방법

## 1. 준비 (한 번만)
압축 파일을 풀면 `kokalim` 폴더가 생깁니다. 탐색기의 "압축 풀기"는 `kokalim\kokalim`처럼 한 겹 더 만들 수 있으니, 안쪽에 `CLAUDE.md`가 바로 보이는 폴더로 이동하세요.

아래 명령은 Windows PowerShell 기준입니다. 한 줄씩 실행하세요. (PowerShell 5.1에서는 `&&`로 명령을 이을 수 없습니다.)
```powershell
# 압축을 푼 폴더로 이동 (예: 바탕화면에 풀었다면)
cd ~\Desktop\kokalim

# git 저장소로 만들기
git init
git add .
git commit -m "콕알림: 프로토타입과 재입고 감시기 초기 버전"

# 감시기 설정 만들기 → monitor\config.json 을 열어 "contact"에 내 이메일 적기
Copy-Item monitor\config.example.json monitor\config.json

# Claude Code 실행
claude
```
Claude Code는 시작할 때 `CLAUDE.md`를 자동으로 읽기 때문에, 지금까지의 기획·결정·원칙을 다시 설명할 필요가 없습니다.

## 2. 첫 번째로 붙여 넣을 말
```
CLAUDE.md와 docs 폴더를 읽고 프로젝트 상황을 3줄로 요약해 줘.
그다음 테스트를 돌려서 통과하는지 확인하고,
roadmap 1단계 첫 항목(실제 치이카와 마켓 확인)을 해 줘.
monitor/config.json에 contact(연락처)가 들어 있는지 먼저 확인하고,
monitor.py --once를 실제 사이트에 한 번만 실행해서 상품 수, 캐릭터별 개수,
태그 종류, 페이지 상한 경고가 나오는지를 보여주고 판별 규칙을 고칠 게 있으면 제안해 줘.
아직 코드는 고치지 마.
```

## 3. 그다음부터 쓸 수 있는 명령
이 폴더의 `.claude/commands/`에 만들어 둔 단축 명령입니다. Claude Code 입력창에 그대로 치면 됩니다.

| 명령 | 하는 일 |
|---|---|
| `/next` | 로드맵에서 다음 할 일 하나를 골라 계획을 설명하고, 동의하면 진행 |
| `/status` | 지금까지 한 일, 남은 일, 테스트 결과 요약 |
| `/explain` | 방금 바꾼 코드를 입문자 눈높이로 설명 (면접 대비용) |

## 4. 팁
- 한 번에 한 단계씩 진행하고, 단계가 끝날 때마다 커밋하세요. (`git add .` 다음 줄에 `git commit -m "…"`)
- 모르는 말이 나오면 "그게 뭐야? 쉽게 설명해 줘"라고 물어보면 됩니다.
- `monitor\config.json`, `.env`에는 웹후크·토큰·연락처가 들어가므로 git에 올라가지 않게 `.gitignore`에 넣어 두었습니다. 공용 디스코드 웹후크는 `.env.example`을 `.env`로 복사해서 적으세요.
