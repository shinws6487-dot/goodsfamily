# 출시 준비 체크리스트 (4단계)

> 이 프로젝트는 **가상 서비스**입니다. 아래 표는 "실제로 출시한다면 무엇을 해야 하는지"를 정리한 것이고, 코드 쪽 준비는 끝냈습니다.
> 실제 신고·등록은 출시를 정할 때 다시 확인합니다. (법·제도는 바뀌므로 그때 출처를 다시 볼 것)

## 법·제도
| 할 일 | 왜 | 어디서 | 코드 준비 |
|---|---|---|---|
| 사업자 등록 | 구매대행 수수료를 받으면 사업 | 홈택스 | 약관·방침의 [ ] 칸 |
| 통신판매업 신고 | 온라인으로 대가를 받고 서비스를 팔면 필요 | 정부24 (구청) | 약관 하단 표시 칸 |
| 관세청 **전자상거래업자 전용 부호** 등록 | 2026-07부터 구매대행업자 등록 의무 (research.md) | 관세청 UNI-PASS | 주문에 `customs_code`·업자 부호 함께 전달 |
| 이용약관 | 취소·환불·책임 범위 | `frontend/terms.html` (초안) | `/legal/terms` |
| 개인정보처리방침 | 통관부호·주소를 모으므로 필수 | `frontend/privacy.html` (초안) | `/legal/privacy` |
| 개인정보 국외 이전 동의 | 해외 창고·배송사에 이름·주소를 넘김 | 신청 화면 동의 체크 | 프로토타입 신청서에 동의 칸 추가됨 |
| PG 계약 | 카드 결제 | 토스페이먼츠 | `PG_PROVIDER=toss` + 키 |
| 카카오 알림톡 | 사업자만 가능 | 카카오 비즈니스 | (나중) |

## 기술
| 할 일 | 상태 |
|---|---|
| `.env` 의 `SECRET_KEY`·`DATA_KEY`·`POSTGRES_PASSWORD` 를 긴 무작위 값으로 | 배포 서버에서 |
| `DEV_LOGIN=0` (닉네임 로그인 끄기), `ADMIN_EMAILS` 지정 | 배포 서버에서 |
| 카카오·구글 개발자 콘솔에 리다이렉트 주소 `https://{도메인}/api/auth/{kakao|google}/callback` 등록 | 도메인 생긴 뒤 |
| HTTPS (리버스 프록시: Caddy 또는 클라우드 로드밸런서) | `uvicorn --proxy-headers` 준비됨 |
| PostgreSQL 백업 (매일, 7일 보관) | 클라우드 DB 기능 사용 |
| 표 구조를 바꿀 때 Alembic 마이그레이션 도입 | 지금은 `create_all` (빈 DB 에서만 안전) |
| 검수 사진 저장소를 서버 폴더 → 클라우드 저장소(S3 등)로 | 지금은 `uploads/` 볼륨 |
| 공식몰 감시는 몰마다 robots.txt·이용 약관을 다시 확인하고, 확인한 몰만 `enabled` | `config.example.json` 의 `verified` |

## 배포 순서 (Docker)
```powershell
Copy-Item .env.example .env     # 값 채우기 (POSTGRES_PASSWORD, SECRET_KEY, DATA_KEY …)
docker compose up -d --build    # web + worker + db
docker compose logs -f worker   # 감시 로그 보기
```
