# FCOACH

**FC 온라인 경기 기록을 읽고, 다음 경기에서 바꿔볼 플레이와 스쿼드를 제안합니다.**

[서비스 열기](https://fcoach.fun/) · [사용자 가이드](https://fcoach.fun/guide) · [개발 문서](docs/README.md) · [API 문서](https://api.fcoach.fun/docs)

[![FCOACH 서비스 소개. 감독명으로 최근 경기를 분석하고, 맞춤 코칭·랭커 비교·경기 추이로 보완점을 찾습니다. COACH톡에 질문하고 공격진 추천·스쿼드 보강으로 다음 경기를 준비합니다.](docs/assets/fcoach-overview.webp)](https://fcoach.fun/)

## 주요 기능

| 기능 | 할 수 있는 일 |
| --- | --- |
| **COACH톡** | 선수 비교, 스쿼드 보강, FSL 전술, 훈련코치, 웹샵을 한국어로 질문할 수 있습니다. “4-4-2 역습 전술 추천해줘” 다음에 “그럼 크로스 위주로는?”이라고 물으면 포메이션을 유지합니다. |
| **경기 분석과 맞춤 코칭** | 닉네임으로 최근 30경기를 불러와 패스·슈팅·수비·볼 운반을 팀과 선수 단위로 살펴봅니다. 개선할 항목, 다음 경기에서 시도할 플레이, 확인할 지표를 함께 보여줍니다. |
| **공격진 추천과 스쿼드 보강** | 포메이션·BP 예산·강화·특성 조건으로 팀컬러별 공격진을 찾습니다. 공개 스쿼드 피드를 연결하면 현재 카드의 교체 후보와 급여·능력치·팀컬러 변화를 비교할 수 있습니다. |
| **랭커 비교와 경기 추이** | 공식경기 랭커 표본과 내 기록을 비교하고, 경기 추이에서 기준 경기 전후에 달라진 지표를 확인합니다. |
| **웹샵 비교** | 공식 판매 정보와 확인된 보상으로 원화·FC·MP 예산별 조합을 비교합니다. 상품별 공식 구매 한도와 사용자가 알려준 구매 수량을 반영합니다. |

## 기술 구조

```mermaid
flowchart LR
    Web["Next.js · React · TypeScript"] --> API["FastAPI · Pydantic"]
    API --> Nexon["Nexon Open API · FC Online 공개 자료"]
    API --- Redis["Redis · 공유 캐시와 작업 상태"]
    API --- SQLite["SQLite · 분석 스냅샷"]
    API -. "일부 질문의 의도 분류" .-> Tunnel["인증된 Cloudflare Worker · Tunnel"]
    Tunnel --> Model["Mac mini · Ollama"]
    Jobs["Mac mini · 백그라운드 갱신"] --> API
```

- **분석**은 경기 응답을 정규화한 뒤 관측된 성공·시도 합계로 지표를 계산합니다. 표본과 누락 여부를 함께 관리하고 랭커 비교 및 맞춤 코칭에 같은 지표 정의를 사용합니다.
- **COACH톡**은 경기·카드·전술·웹샵처럼 데이터가 있는 질문을 전용 로직으로 처리합니다. 일부 표현의 의도 분류에 모델을 사용하고, 기준가·경기 지표·웹샵 기댓값은 서버에서 계산합니다.
- **운영**에서는 Vercel 웹과 API를 분리합니다. Redis로 캐시·중복 요청 방지·이어 묻기 상태를 공유하고, 별도 갱신 작업으로 웹샵·랭커·공격진 시세 자료를 준비합니다. Vercel 인스턴스의 SQLite는 장기 저장을 보장하지 않습니다.

구성도와 데이터 흐름은 [시스템 구조](docs/architecture.md), 출시와 장애 대응은 [배포 가이드](docs/DEPLOYMENT.md)에서 확인할 수 있습니다.

## 로컬 실행

Python 3.11과 Node.js 22를 기준으로 개발·검증합니다.

```bash
git clone https://github.com/minzai0116/fcoach.git
cd fcoach
cp .env.example .env
cp apps/web/.env.example apps/web/.env.local
make init
make init-db
npm ci --prefix apps/web
```

실제 경기를 조회하려면 루트 `.env`에 `NEXON_OPEN_API_KEY`를 설정하고 `HABIT_LAB_ENABLE_LIVE_MATCH_SYNC=1`을 켭니다. COACH톡을 로컬에서 실행하려면 같은 파일에 `HABIT_LAB_ENABLE_SQUAD_SCOUT=1`과 `HABIT_LAB_ENABLE_LOCAL_SCOUT_COACH=1`을, `apps/web/.env.local`에는 `NEXT_PUBLIC_ENABLE_SQUAD_SCOUT=1`을 추가합니다.

두 터미널에서 프로젝트 루트 기준으로 각각 `make api`, `make web`을 실행합니다. [로컬 웹](http://localhost:3000) · [로컬 OpenAPI](http://127.0.0.1:8000/docs)

```bash
make test
cd apps/web
node --test tests/*.test.cjs
npm run build
```

## 데이터와 라이선스

공개 스쿼드 피드는 저장된 설정입니다. 과거 경기의 설정 사용 여부나 특성·훈련코치 발동 여부는 확인할 수 없습니다. FSL 실전 전술은 출처를 표시하며, 해당 포메이션의 자료가 없으면 공식 가이드에 근거한 코치 제안을 제공합니다. 원천 데이터 보관과 표본 기준은 [데이터 명세](docs/DataSpec.md)에 정리했습니다.

FCOACH는 비공식 FC 온라인 팬 프로젝트입니다. 이 저장소의 소스코드는 [MIT 라이선스](LICENSE)를 따르며 FC 온라인 데이터·이미지·상표의 권리는 각 권리자에게 있습니다. [Nexon Open API](https://openapi.nexon.com/)
