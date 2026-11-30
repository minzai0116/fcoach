# FCOACH 배포 가이드

| 서비스 | Vercel 프로젝트 | 저장소 경로 | 운영 주소 |
| --- | --- | --- | --- |
| 웹 | `web` | `apps/web` | [fcoach.fun](https://fcoach.fun/) |
| API | `fcoach-api` | `apps/api` | [api.fcoach.fun](https://api.fcoach.fun/health) |

두 프로젝트의 Vercel 실행 리전은 서울(`icn1`)입니다. GitHub 기본 브랜치는 `main`이며, 연결된 Vercel 프로젝트에서 커밋의 배포 상태를 확인합니다. 웹과 API가 각각 배포되므로 응답 필드를 추가할 때는 기존 웹과 새 API, 새 웹과 기존 API가 함께 동작하는지 확인합니다.

## 환경 설정

| 위치 | 주요 설정 |
| --- | --- |
| API | `NEXON_OPEN_API_KEY`, `HABIT_LAB_ENABLE_LIVE_MATCH_SYNC`, `HABIT_LAB_NEXON_REQUESTS_PER_SECOND`, `HABIT_LAB_CORS_ORIGINS`, `REDIS_URL` |
| 웹 | `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_ENABLE_SQUAD_SCOUT` |
| COACH톡 | API의 `HABIT_LAB_ENABLE_SQUAD_SCOUT`, `HABIT_LAB_ENABLE_REMOTE_SCOUT_COACH`, 모델 연결과 공유 상태 설정. [모델 및 갱신 작업](model-operations.md) |

- 환경별 URL과 키는 Vercel의 Production·Preview 설정에 따로 보관합니다. `NEXT_PUBLIC_` 변수는 웹에서 읽을 수 있으므로 API 키와 운영 인증 키는 서버 설정에만 보관합니다.
- 집계 조회·랭커 수동 갱신이 필요한 환경에서만 용도별 관리자 키를 발급해 Vercel의 서버 비밀 변수로 등록합니다. 저장소에 올리는 환경 설정 파일은 값 없는 키 예시를 담은 `.env.example`을 사용합니다.
- 운영 웹은 `https://api.fcoach.fun`을 사용합니다. CORS는 실제 사용하는 웹 주소를 허용하고, Preview를 연결할 때는 Preview의 허용 범위를 별도로 확인합니다.
- 일반 운영 환경에서는 디버그 경로를 비활성화합니다. 관리자 요약 경로는 활성화 설정과 관리자 키가 모두 필요합니다.
- Redis는 공유 캐시·락과 운영 스냅샷을 위한 구성입니다. Vercel의 SQLite는 인스턴스 안의 임시 파일이므로 데이터 백업과 복구를 별도로 계획합니다.
- 운영 호출 속도는 발급받은 Nexon 키의 단계와 함께 확인합니다. [분석 조회 성능 설정](analysis-performance.md)

## 배포 확인

1. `make test`와 웹 테스트·빌드를 확인합니다. [로컬 검증 명령](../README.md#로컬-실행)
2. 운영에 넣을 변경 파일과 커밋을 확인한 뒤 `main`에 반영합니다.
3. [GitHub Actions](https://github.com/minzai0116/fcoach/actions)와 Vercel에서 같은 커밋을 확인합니다. 웹·API 수정이 모두 있다면 두 프로젝트의 배포 완료를 확인합니다.
4. [API 헬스체크](https://api.fcoach.fun/health)와 [COACH톡](https://fcoach.fun/coach)을 열어 운영 주소가 새 배포로 연결됐는지 확인합니다.
5. 변경에 맞는 실사용 경로를 실행합니다. 경기 분석은 표본과 진행 상태, COACH톡은 첫 질문과 이어 묻기, 공격진 추천은 같은 조건의 검색 결과와 진행 상태를 확인합니다. 웹샵·랭커 변경이면 운영 스냅샷의 갱신 시각과 표시 데이터를 확인합니다.

## 장애 대응과 롤백

- 웹 자산 또는 화면 오류는 Vercel에서 이전 정상 웹 배포로 되돌립니다. API 응답이 달라진 장애는 이전 정상 API 배포로 복원하고 현재 웹과 호환되는지 확인합니다.
- 모델만 장애인 경우 모델 중단 스위치를 사용합니다. 외부 조회가 느리거나 429가 늘면 Redis 상태, 요청 제한, 키의 호출량과 외부 오류를 먼저 확인합니다. [모델 및 갱신 작업](model-operations.md)
- 랭커·웹샵 데이터는 갱신 작업의 성공 시각과 API 응답을 함께 확인합니다. 롤백 후에도 데이터의 기준 시각을 다시 점검합니다.
