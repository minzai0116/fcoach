# 시스템 구조

| 구성 | 책임과 코드 |
| --- | --- |
| 웹 | Next.js 앱과 TypeScript. 화면 진입점은 [앱](../apps/web/app), 경기 분석·COACH톡 화면은 [코칭 컴포넌트](../apps/web/components/coaching)에 있습니다. |
| API | FastAPI가 요청 검증·오류 변환·요청 제한을 처리합니다. [라우트](../apps/api/app/main.py)에서 [서비스 모듈](../apps/api/app/services)을 호출합니다. |
| 저장·캐시 | [SQLite](../apps/api/app/db.py)는 경기 원본과 분석 스냅샷을 관리합니다. [Redis](../apps/api/app/services/cache.py)는 선택 구성으로 인스턴스 간 캐시·락과 코치·검색 상태를 공유합니다. 운영 배포에서는 랭커·웹샵·공격진 시세 스냅샷을 Redis로 읽습니다. |
| 모델 | API가 필요할 때 인증된 Cloudflare Worker와 Tunnel을 거쳐 맥미니의 Ollama에 요청합니다. 다수의 정형 질문과 수치 계산은 API에서 처리합니다. [모델 및 갱신 작업](model-operations.md) |
| 백그라운드 작업 | 맥미니에서 [웹샵](../scripts/refresh_scout_shop.py), [랭커 집계](../apps/api/scripts/publish_ranker_benchmark.py), [공격진 시세](../scripts/refresh_attack_market.py)를 갱신합니다. |

## 경기 분석

1. 닉네임에서 구단주 식별자를 조회하고 경기 목록과 상세 기록을 불러옵니다.
2. 같은 요청에는 캐시된 경기와 메타데이터를 재사용합니다. 이미 같은 분석이 진행 중이면 공유 락으로 중복 호출을 억제합니다.
3. 경기·선수·슈팅 기록을 집계하고 확정된 표본에서 팀 지표, 선수별 결과, 랭커 비교를 만듭니다. 공개 피드를 선택한 경우 작성자·모드·카드·강화·등록 자리를 확인합니다.
4. 웹은 실제 분석 단계와 결과를 표시합니다. 두 경기 구간의 변화는 관측값 차이로 표시합니다. [비교·집계 방식](comparison-methods.md)

## COACH톡

- [질문 처리](../apps/api/app/services/scout_coach.py)는 재화와 게임 용어를 해석하고 카드 비교, 스쿼드 보강, 전술, 상점 등의 전용 로직으로 보냅니다. 최근 분석과 대화 조건은 만료되는 키로 참조합니다. 예를 들어 포메이션 변경을 지정하지 않은 플레이스타일 후속 질문에는 직전 전술의 포메이션을 적용합니다.
- [FSL 전술](../apps/api/app/services/scout_tactics.py)은 같은 포메이션의 확인된 전술 기록을 보여줍니다. 필요한 설정이 자료에 없으면 [코치 제안](../apps/api/app/services/scout_tactic_presets.py)이 공식 가이드의 설정 범위와 포지션 역할을 근거로 시작값과 적용 후 확인할 지표를 제시합니다.
- [웹샵](../apps/api/app/services/scout_shop.py)은 예산·공식 구매 한도·사용자가 알려준 구매 수량으로 조합을 계산합니다. 판매 중인 상품과 가치를 확인한 보상이 계산 범위에 들어갑니다. 확정 BP와 기댓값은 별도 결과로 표시합니다.

## 공격진 추천

- [조합 계산](../apps/api/app/services/attack_scout.py)이 예산과 포메이션, 강화 범위, 특성, 팀컬러 조건을 적용합니다. 추천과 카드 상세의 시세는 관측된 기준가입니다.
- 넓은 범위의 검색은 [작업 상태](../apps/api/app/services/attack_search.py)를 통해 진행률과 결과를 조회합니다. [시세 스냅샷](../apps/api/app/services/attack_market.py)은 재사용 빈도가 높은 검색 조건의 준비 작업에 쓰이며, 검색은 요청에 지정된 팀컬러 범위를 사용합니다.
- 같은 조건의 첫 조회와 재조회는 별도로 측정합니다. API가 반환하는 `timings_ms`와 외부 데이터 조회를 비교하면 캐시 재사용의 효과를 확인할 수 있습니다.
