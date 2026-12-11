# COACH톡 모델 및 갱신 작업

## 모델 연결

브라우저는 Vercel API에 요청합니다. API는 모델이 필요한 질문만 인증된 Cloudflare Worker로 보냅니다. Worker의 `/api/chat`은 Workers VPC Tunnel을 거쳐 맥미니의 내부 Ollama로 전달됩니다. 웹은 모델 서버에 직접 연결하지 않습니다. [Cloudflare Workers VPC 터널](https://developers.cloudflare.com/workers-vpc/configuration/tunnel/) · [Ollama FAQ](https://docs.ollama.com/faq)

| API 설정 | 용도 |
| --- | --- |
| `HABIT_LAB_ENABLE_SQUAD_SCOUT=1`, `HABIT_LAB_ENABLE_REMOTE_SCOUT_COACH=1` | 운영 COACH톡 API 활성화 |
| `HABIT_LAB_SCOUT_MODEL_TRANSPORT=ollama`, `HABIT_LAB_SCOUT_MODEL_NAME=qwen3.5:4b` | Ollama 호출 방식과 모델 |
| `HABIT_LAB_SCOUT_MODEL_URL` | 인증된 Worker의 HTTPS 기본 주소. API에서 `/api/chat`을 붙입니다. |
| `HABIT_LAB_SCOUT_ACCESS_CLIENT_ID`, `HABIT_LAB_SCOUT_ACCESS_CLIENT_SECRET` | Worker에서 검증하는 서버 인증 값 |
| `REDIS_URL`, `HABIT_LAB_REQUIRE_SHARED_COACH_STATE=1` | 요청 제한, 모델 동시 처리 한도, 검색·대화 상태 공유 |
| `HABIT_LAB_CACHE_NAMESPACE` | Redis 키 접두사. Preview와 운영의 저장 공간을 구분합니다. |

- 운영과 Preview의 모델 인증 값과 Redis 연결을 분리합니다. Worker는 인증과 경로를 확인한 뒤 요청을 전달합니다.
- 모델과 터널은 사용자 LaunchAgent로 실행합니다. 내부 Ollama는 루프백에서 수신하고, 모델 예열은 [예열 스크립트](../scripts/warm_scout_model.sh)로 실행합니다.
- API의 모델 슬롯은 최대 4개입니다. 맥미니는 2개를 병렬 처리하고 2개까지 대기시킵니다. 실제 호출 동작은 [추론 모듈](../apps/api/app/services/scout_inference.py)에서 확인합니다.
- 장애 중에는 `HABIT_LAB_SCOUT_MODEL_DISABLED=1` 또는 해당 Redis 환경의 `scout-model:disabled` 키로 모델 호출을 중단할 수 있습니다. 접두사를 쓰는 환경에서는 해당 접두사가 포함된 키를 사용합니다.
- 전원 복구로 맥미니가 시동된 뒤에도 FileVault 잠금 해제와 사용자 로그인 세션이 필요합니다. 로그인 뒤 LaunchAgent, Worker 경로, 실제 COACH톡 요청을 차례로 확인합니다.

## COACH톡 질문 기록

운영 API는 답변을 보낸 뒤 질문 유형과 처리 결과를 내부 수신기에 전달합니다. 보관 안내가 표시된 웹에서 보낸 요청에는 연락처 등 알려진 형식을 가린 질문도 함께 전달합니다. 버튼으로 답변 옵션을 조정한 요청은 질문 집계에서 제외합니다. 맥미니에 연결되지 않으면 답변은 계속 제공되며, 해당 기록은 건너뜁니다.

기록은 맥미니의 `~/.config/fcoach-production/coach-feedback/questions.sqlite3`에만 저장합니다. 기한이 지난 내용은 수신기가 시간 단위로 지웁니다. 질문은 7일, 날짜별 건수는 최근 30일을 보관합니다. 운영 확인은 저장소의 `apps/api`에서 실행합니다.

```bash
PYTHONPATH=. ../../.venv/bin/python scripts/coach_feedback.py report --limit 30
```

Cloudflare의 전용 [전달 Worker](../scripts/coach_feedback_worker.mjs)는 `COACH_FEEDBACK` Workers VPC Service를 통해 맥미니의 `127.0.0.1:8769`로 연결합니다. 수신기와 Worker는 같은 전용 비밀값을 사용합니다. API에는 `HABIT_LAB_COACH_FEEDBACK_URL`과 `HABIT_LAB_COACH_FEEDBACK_KEY`를 설정하고, 웹의 질문 공유와 보관 안내는 `NEXT_PUBLIC_ENABLE_COACH_QUESTION_FEEDBACK=1`로 함께 켭니다. 수신기와 전달 경로를 검증한 뒤에 웹 설정을 켭니다. 운영과 테스트의 저장 디렉터리와 키는 분리합니다.

## 데이터 갱신

| 자료 | 실행 방식 | 운영 확인 |
| --- | --- | --- |
| 웹샵 상품·수수료 쿠폰 | [웹샵 갱신](../scripts/refresh_scout_shop.py)을 15분마다 실행합니다. 공식 쿠폰 공지는 해당 작업에서 한 시간 간격으로 확인합니다. | `/internal/scout-shop/snapshot` 발행 성공과 웹샵 답변의 기준 시각을 비교합니다. |
| 패치·정기점검 공지 | 맥미니의 `com.fcoach.production-patch-notices` 작업이 매주 금요일 오전 10시(KST)에 [정기점검 공지 갱신](../scripts/refresh_scout_patches.py)을 실행합니다. 스크립트의 `--url`에는 운영 API의 `/internal/scout-patches/snapshot` 주소를, `--key-file`에는 공식 웹샵 발행과 같은 키 파일을 지정합니다. | 발행 로그의 최신 점검일을 COACH톡 답변 및 공식 출처와 비교합니다. 저장된 자료가 없으면 공식 공지를 조회하고 15분간 캐시합니다. |
| 랭커 평균 | [랭커 발행](../apps/api/scripts/publish_ranker_benchmark.py)을 매일 새벽 4시에 실행하고 실패 시 시간 단위로 재시도합니다. 당일 이미 성공했으면 건너뜁니다. | `/internal/rankers/snapshot` 발행 성공, 랭커 비교의 표본과 갱신 시각을 봅니다. |
| 공격진 시세 | 맥미니에서 [시세 갱신](../scripts/refresh_attack_market.py)을 1시간마다 실행합니다. 최근 2시간 내 반복 조회된 조건 중 스냅샷이 없는 조건을 먼저 선택하고, 다음 실행 전 만료될 조건도 갱신 대상으로 봅니다. 전체 소속 팀컬러 시세를 동시 최대 32건으로 조회해 2시간 유효한 스냅샷을 발행합니다. 스냅샷이 없는 조건은 실시간으로 조회하고, 전체 검색을 완료했다면 같은 추천 결과를 시세의 남은 유효기간 동안 재사용합니다. 개별 실시간 조회 자료는 5분간 재사용합니다. | 발행 로그의 팀컬러 수, 답변의 시세 확인 시각, `io_metrics.nexon_cards`와 `timings_ms`를 확인합니다. [시세 스냅샷 코드](../apps/api/app/services/attack_market.py) |
| 카드 능력치·고유 특성 | 같은 작업이 조회한 카드 중 최대 96장씩 1강 능력치·고유 특성을 맥미니 SQLite에 저장하고 운영 Redis로 발행합니다. 이전 실행에서 대기한 카드도 이어서 처리합니다. | 발행 로그의 `card_catalog` 집계와 카드 상세의 강화별 능력치를 확인합니다. 사전 저장 자료는 한국시간 목요일 0시를 기준으로 만료됩니다. |

발행용 값은 갱신 작업의 키 파일과 운영 API에 보관합니다. API는 각 작업에 대응하는 `HABIT_LAB_SHOP_PUBLISH_KEY`, `HABIT_LAB_RANKER_PUBLISH_KEY`, `HABIT_LAB_ATTACK_MARKET_PUBLISH_KEY`로 발행을 검증한 뒤 Redis를 갱신합니다.

웹샵 발행 작업은 `HABIT_LAB_SHOP_PRODUCTION_PUBLISH_URL`과 `HABIT_LAB_SHOP_PRODUCTION_PUBLISH_KEY_FILE`을 사용합니다. 랭커 스크립트와 공격진 시세 스크립트의 인수는 해당 스크립트에서 확인합니다.

## 모델 성능 검증

보호된 Preview 주소의 모델 왕복 시간을 측정합니다. API와 실행 환경에 같은 `HABIT_LAB_SCOUT_BENCHMARK_KEY`를 설정하고, Preview 보호 우회가 필요하면 실행 환경에 `VERCEL_AUTOMATION_BYPASS_SECRET`도 설정합니다. [벤치마크 스크립트](../scripts/benchmark_scout_coach.py)

```bash
python3 scripts/benchmark_scout_coach.py \
  --base-url "$FCOACH_API_PREVIEW_URL" \
  --concurrency 1 2 4 6 --output /tmp/fcoach-coach-benchmark.json
```

첫 호출과 재호출의 모델 왕복 시간·동시 요청 p95·실패율을 구분합니다. 이후 일반 COACH톡 경로에서 선수 비교와 전술 질문을 보내 외부 데이터 조회와 화면 표시까지 걸리는 시간을 확인합니다.
