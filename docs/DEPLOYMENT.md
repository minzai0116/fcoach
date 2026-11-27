# FCOACH 배포 가이드

이 문서는 현재 공개 서비스 기준인 `Web(Next.js)` + `API(FastAPI)`의 Vercel 배포 절차를 정리합니다.
다만 API가 serverless + 로컬 SQLite로 동작하는 경우 데이터 지속성에 제약이 있습니다.

## 1. 사전 검증

```bash
cd <repo-root>
make test
cd apps/web && npm run build
```

검증 포인트:
- `.env`/키 파일이 커밋되지 않았는지 확인
- Open API 키가 로컬 파일이 아닌 플랫폼 환경변수로 주입되는지 확인

## 2. GitHub 업로드

```bash
cd <repo-root>
git add <release-files>
git diff --cached --stat
git commit -m "chore: release prep"
git push origin main
```

## 3. API 배포 (Vercel)

프로젝트: `fcoach-api`

필수 환경변수:
- `NEXON_OPEN_API_KEY`
- `HABIT_LAB_ENABLE_DEBUG_ENDPOINTS=0`
- `HABIT_LAB_AUTO_RANKER_SYNC=0`
- `HABIT_LAB_ENABLE_ANALYTICS_SUMMARY=0`
- `HABIT_LAB_ANALYTICS_ADMIN_KEY=<LONG_RANDOM_SECRET>`

데모/미리보기용:
- `HABIT_LAB_DB_PATH=/tmp/habit_lab.sqlite3`
- `POSTHOG_API_KEY` (선택)

주의:
- Vercel serverless 인스턴스의 로컬 파일은 지속 저장되지 않습니다.
- 따라서 `matches_raw`, `user_metrics_snapshot`, `experiment_eval`, `analytics_events`는 장기 운영 기준의 영속 저장소로 보기 어렵습니다.
- 공개 데모나 짧은 검증에는 사용할 수 있지만, 장기 운영 시에는 관리형 DB 또는 persistent volume 환경으로 전환해야 합니다.

헬스체크:
- `GET https://fcoach-api.vercel.app/health`

## 4. Web 배포 (Vercel)

프로젝트: `web`

필수 환경변수:
- `NEXT_PUBLIC_API_BASE_URL=https://fcoach-api.vercel.app`

주의:
- 웹 전역 Basic Auth는 제거된 상태입니다.
- 운영 로그는 API 관리자 키로만 조회됩니다.

## 5. 도메인 연결 (`fcoach.fun`)

- 메인: `fcoach.fun`
- 서브: `www.fcoach.fun`

현재 정책:
- `www.fcoach.fun` 요청은 `https://fcoach.fun`으로 308 영구 리다이렉트

검증 명령:

```bash
curl -I https://www.fcoach.fun
curl -I https://fcoach.fun
```

## 6. 운영 체크리스트

- [ ] `events/summary` 보호 키 주기적 교체
- [ ] 429 급증 시 `REDIS_URL` 연결 상태와 Nexon Open API 사용량 확인
- [ ] 랭커 동기화 배치 주기 점검(일 1회 권장)
- [ ] 장애 대응용 상태 점검: `/health`
- [ ] 배포 직후 모바일 동작(검색/탭/선수 리포트) 확인

## 7. 선택: Upstash Redis 캐시

Redis는 SQLite를 대체하지 않고, Vercel 인스턴스 사이에서 닉네임 조회/경기 데이터 캐시와 중복 분석 방지 락을 공유하는 용도입니다.

적용 절차:

1. Upstash Redis에서 무료 Redis DB를 생성합니다.
2. Connect 메뉴에서 `rediss://...` 형식의 Redis URL을 복사합니다.
3. API 프로젝트에 `REDIS_URL` 환경변수로 추가합니다.
4. API를 재배포합니다.

```bash
cd apps/api
pbpaste | npx vercel env add REDIS_URL production
npx vercel deploy --prod --yes
```

Redis가 없으면 기존처럼 메모리 캐시로 동작하지만, Vercel 인스턴스가 여러 개일 때 중복 Open API 호출을 막는 효과는 제한됩니다.

## 맥미니에서 AI 코치 운영 준비

브라우저는 기존 Vercel API를 호출합니다. API는 필요한 질문만 Cloudflare Access를 거쳐 맥미니의 Ollama로 전달합니다. 카드, 전술, 경기 기록과 웹샵 기댓값 계산은 기존 API에 있습니다.

### 맥미니 및 네트워크

1. 운영용 Ollama를 `127.0.0.1:11435`에 실행합니다. 시작 설정은 `OLLAMA_HOST=127.0.0.1:11435`, `OLLAMA_NUM_PARALLEL=2`, `OLLAMA_MAX_QUEUE=2`, `OLLAMA_MAX_LOADED_MODELS=1`입니다. `qwen3.5:4b`를 준비하고 장기 운영 시 같은 환경변수가 재로그인 후에도 적용되도록 실행 설정에 보관합니다. 현재 개발용 11434 포트와 분리해 검증합니다. [Ollama 환경과 대기열](https://docs.ollama.com/faq)
2. `fcoach.fun`의 권한 DNS는 Vercel입니다. 기존 서비스의 DNS를 그대로 두고 검증하려면 이미 Cloudflare에서 관리하는 별도 도메인에 추론 호스트를 정합니다. 같은 도메인을 쓰려면 전체 DNS 레코드 이전과 검증 일정을 별도로 잡습니다. Vercel DNS를 유지하면서 같은 도메인에서 Cloudflare의 부분 CNAME 설정을 쓰려면 Business 또는 Enterprise 플랜이 필요합니다. [Cloudflare DNS 구성](https://developers.cloudflare.com/dns/zone-setups/partial-setup/)
3. 추론 호스트 전체에 Access 자체 호스팅 앱을 만들고 `Service Auth` 정책으로 Vercel Preview 전용 서비스 토큰을 지정합니다. Access 앱을 먼저 구성한 뒤, 동일한 호스트의 `/api/chat` 한 경로를 아래와 같이 연결합니다. Cloudflare Tunnel은 포트 포워딩 없이 맥미니에서 외부로 연결합니다. [서비스 토큰](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/) · [Tunnel 경로 설정](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/local-management/configuration-file/) · [Access 검증 옵션](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/origin-parameters/)

```yaml
tunnel: <tunnel-uuid>
credentials-file: /absolute/path/to/tunnel-credentials.json
ingress:
  - hostname: inference.example.com
    path: ^/api/chat$
    service: http://127.0.0.1:11435
    originRequest:
      access:
        required: true
        teamName: <zero-trust-team-name>
        audTag:
          - <access-app-audience-tag>
  - service: http_status:404
```

로컬 관리형 Tunnel을 쓸 때 `cloudflared tunnel ingress validate`로 설정을 검증합니다. macOS에서 앱 로그인과 무관하게 운영하려면 자동 시작 방식과 정전·절전 복구까지 시험합니다. [macOS 서비스 시작 방식](https://developers.cloudflare.com/tunnel/features/locally-managed-tunnels/as-a-service/macos/)

### Vercel Preview 연결

| 환경변수 | 설정 |
| --- | --- |
| `HABIT_LAB_SCOUT_MODEL_TRANSPORT` | `ollama` |
| `HABIT_LAB_SCOUT_MODEL_URL` | `https://inference.example.com` |
| `HABIT_LAB_SCOUT_ACCESS_CLIENT_ID` | Access 서비스 토큰 Client ID |
| `HABIT_LAB_SCOUT_ACCESS_CLIENT_SECRET` | Access 서비스 토큰 Client Secret |
| `HABIT_LAB_SCOUT_MODEL_NAME` | `qwen3.5:4b` |
| `HABIT_LAB_SCOUT_BENCHMARK_KEY` | 보호된 벤치마크 전용 키 |
| `HABIT_LAB_ENABLE_REMOTE_SCOUT_COACH` | 모델 검증은 `0`, Preview에서 실제 AI 코치 검증은 `1` |
| `HABIT_LAB_ENABLE_SQUAD_SCOUT` | 실제 코치 API를 사용할 때 `1` |
| `REDIS_URL` | 대화 문맥, IP별 요청 제한, 모델 동시 처리 한도, 전체 팀컬러 검색 상태를 인스턴스 간 공유 |
| `HABIT_LAB_REQUIRE_SHARED_COACH_STATE` | `1`. Redis가 응답하지 않으면 원격 모델과 전체 팀컬러 작업의 새 요청을 중단합니다. 선수 카드 비교 등 모델을 호출하지 않는 기능은 계속 이용할 수 있습니다. |
| `HABIT_LAB_CACHE_NAMESPACE` | 분리된 Redis 인스턴스를 권장합니다. 같은 인스턴스를 쓰는 Preview에서는 운영과 다른 접두사를 설정합니다. |

위 설정은 API 프로젝트의 서버 환경변수로 저장합니다. 웹 프로젝트에서 AI 코치 메뉴를 노출할 때는 `NEXT_PUBLIC_ENABLE_SQUAD_SCOUT=1`을 적용합니다. 운영 토큰과 Preview 토큰은 별도로 관리합니다.

현재 서울 웹 Preview의 요청은 같은 배포의 API에서 검증한 뒤, 인증된 Cloudflare Worker의 `/api/chat`에서 Workers VPC Tunnel을 거쳐 맥미니의 `127.0.0.1:11435`로 전달합니다. Workers VPC 연결에는 QUIC이 필요합니다. [Cloudflare Workers VPC 터널](https://developers.cloudflare.com/workers-vpc/configuration/tunnel/)

웹 프로젝트의 Preview 환경에는 도쿄 리전의 `fcoach-preview-redis`가 TLS `REDIS_URL`을 제공합니다. Upstash 무료 플랜의 명령 한도는 월 50만 건이며 자동 유료 전환은 꺼져 있습니다. [Upstash 무료 플랜](https://upstash.com/pricing/redis)

모델은 서버 전체에서 4건까지만 동시에 받습니다. 맥미니가 2건을 처리하고 나머지 2건이 대기합니다. 장애 중에는 Redis에서 `scout-model:disabled` 키를 설정하면 다음 요청부터 모델만 중단되고, 키를 삭제하면 재개됩니다. 접두사를 설정한 환경은 `<접두사>:scout-model:disabled`를 사용합니다. Redis 접속 정보를 출력하거나 셸 명령 기록에 남기지 않습니다.

맥미니의 시스템 설정 → 에너지에서 전원 연결 시 자동 시동을 활성화합니다. 모델과 터널은 `RunAtLoad`와 `KeepAlive`가 설정된 사용자 LaunchAgent로 실행하고, 로그인 직후에는 `scripts/warm_scout_model.sh`를 별도의 `RunAtLoad` 작업으로 실행합니다. 전원이 완전히 끊겼다면 시동 화면에서 FileVault 사용자의 Mac 로그인 암호를 입력하세요. Apple Silicon과 macOS 26 이상은 원격 로그인 및 네트워크가 마련된 경우 SSH에서 수동 잠금 해제도 지원합니다. 현재 LaunchAgent는 사용자 로그인 세션에 의존하며 SSH 잠금 해제 후 서비스가 올라오는지는 별도로 확인해야 합니다. [Apple 자동 시동 설정](https://support.apple.com/en-gb/125517) · [Apple FileVault 관리](https://support.apple.com/en-gb/guide/security/sec8447f5049/web)

### 운영 반영 전 준비

- 서울 `fcoach-api`의 Production에 모델 접속 설정과 운영 전용 인증 토큰을 보관하고, 운영 Redis에 공유 상태와 웹샵 자료를 받도록 연결합니다. `HABIT_LAB_ENABLE_SQUAD_SCOUT`와 `HABIT_LAB_ENABLE_REMOTE_SCOUT_COACH`는 해당 설정을 검증한 뒤 켭니다.
- 웹샵 자료는 맥미니의 `scripts/refresh_scout_shop.py`가 15분마다 발행합니다. `HABIT_LAB_SHOP_PRODUCTION_PUBLISH_URL`에 운영 API의 `/internal/scout-shop/snapshot` HTTPS 주소를 설정합니다. `HABIT_LAB_SHOP_PRODUCTION_PUBLISH_KEY_FILE`에는 웹샵 발행 키 파일 경로를 설정하고 운영 API에는 동일한 키를 `HABIT_LAB_SHOP_PUBLISH_KEY`에 저장합니다. 운영 Redis에는 API를 통해서만 이 자료를 저장합니다. 발행 로그의 `production_published`와 실제 웹샵 답변을 함께 확인합니다.
- 같은 작업이 공식 이벤트 목록과 보상 안내를 한 시간마다 확인해 수수료 쿠폰도 발행합니다. 수집 장애 때는 최대 48시간 동안 마지막 집계를 보존하며, 답변에는 수령·사용 기한이 남은 경로만 표시합니다. 발행 로그에서 `coupon_routes`를 확인할 수 있습니다.
- 랭커 평균은 맥미니 사용자 LaunchAgent `com.fcoach.production-rankers`가 매일 오전 4시(한국 시간)에 갱신합니다. `apps/api/scripts/publish_ranker_benchmark.py`에 운영 API의 `/internal/rankers/snapshot` 주소, 전용 키 파일, 당일 성공 기록 파일을 전달합니다. 로그인 직후나 시간 단위 재시도에서 당일 작업이 이미 성공했다면 종료합니다. 운영 API에 같은 키를 `HABIT_LAB_RANKER_PUBLISH_KEY`로 저장하면 요청에 의한 수집을 끄고, 인증된 집계만 Redis에 저장합니다. 집계 실패 시 기존 유효본을 보존합니다.
- 전체 팀컬러 응답의 `timings_ms`에는 카탈로그, 조합 검색, 랭커·특성 확인 시간이 각각 기록됩니다. 동일 조건으로 첫 검색과 재조회를 따로 측정합니다.
- 새 API의 헬스체크와 실제 코치 질문을 확인한 뒤 웹 Production에서 `NEXT_PUBLIC_ENABLE_SQUAD_SCOUT=1`을 적용합니다. 문제가 생기면 웹 플래그를 내리고 필요 시 직전 API 배포를 복원합니다.

### 검증 및 공개 순서

1. 토큰 없이 `/api/chat` 요청이 거절되고, 유효 토큰을 쓰더라도 `/api/tags` 등 다른 경로가 404인지 확인합니다.
2. 서울 리전의 보호된 API Preview에서 고정 테스트 질문으로 동시 요청 1·2·4·6개의 첫 응답, p95, 실패율을 측정합니다. 아래 벤치마크 명령의 동시 요청 인수를 사용합니다.
3. Preview의 일반 코치 경로에서 분석 기록, 선수 비교 후속 질문, 웹샵 질문과 맥미니 중단 시 응답을 확인합니다. 출시 후에는 모델 중단 시 코치 기능 플래그를 내리거나 직전 API 배포로 되돌릴 수 있습니다.

**2026-11-26 로컬 측정**

M4 Pro 24GB, Ollama 동시 처리 1, 대기열 3. 첫 응답 3.02초, 동시 요청 1·2·4·6에서 클라이언트 p95는 각각 1.09·0.56·0.96·1.29초였습니다. 첫 요청과 후속 42건은 고정된 합성 질문이며 모두 기대 분류에 성공했습니다. Vercel 및 터널 왕복 시간과 실제 전체 코치 사용량은 Preview에서 측정합니다.

## 외부 GPU 대안 및 벤치마크 명령

서울 리전의 `fcoach-api`에서 GPU 서버에 HTTPS로 요청합니다. Qwen은 질문의 의도를 분류하고, 선수 추천과 경기 기록 해석은 기존 API가 처리합니다.

### GPU 비용 비교

2026년 11월 25일 공개 요금 기준의 USD 예시입니다. 표의 사용 시간은 GPU가 과금 상태에 있는 시간입니다. 스토리지, 네트워크, 세금, Vercel 비용은 별도입니다.

| 방식 | 시간당 | 비용 예시 | 공식 근거 |
| --- | ---: | ---: | --- |
| Runpod Serverless RTX 4090 | $1.34 | 10시간 $13.40 / 100시간 $134 | [GPU 요금](https://www.runpod.io/product/serverless), [Qwen3.5 4B 배포](https://www.runpod.io/models/qwen-qwen3-5-4b) |
| Runpod Serverless L4 등 24GB | $0.75 | 10시간 $7.50 / 100시간 $75 | [GPU 요금](https://www.runpod.io/product/serverless) |
| Modal Serverless L4 | 기본 $0.7992 / 한국 지정 시 GPU $1.3986 | 한국 지정 10시간 $13.99 / 100시간 $139.86 | [요금](https://modal.com/pricing), [리전 배정과 할증](https://modal.com/docs/guide/region-selection) |
| Runpod Secure Cloud RTX A5000 / RTX 4090 상시 | $0.27 / $0.89 | 730시간 $197.10 / $649.70 | [공개 Secure Cloud 요금 예시](https://www.runpod.io/articles/guides/ai-server-cost) |

첫 검증은 Runpod이 모델 배포 안내에서 권장하는 RTX 4090으로 시작합니다. 같은 질문을 L4에서 재측정하면 속도와 비용 차이를 비교할 수 있습니다. Flex는 모델 시작과 요청 처리, 유휴 대기에도 과금됩니다. Modal 한국 리전은 L4 할당 가능 여부와 실제 HTTP 경로를 확인해야 하며 CPU·메모리 요금이 추가됩니다. [Runpod 과금 범위](https://docs.runpod.io/serverless/pricing), [Modal 지역별 네트워크 경로](https://modal.com/docs/guide/region-selection)

### 비공개 Preview 연결

1. Runpod Hub의 vLLM Serverless에서 `Qwen/Qwen3.5-4B`를 사용합니다. 24GB RTX 4090, Max Model Length 4096, Flex 워커 최대 1대로 첫 테스트를 맞춥니다. 워커 유형과 GPU 리전은 두 번째 서버와 비교할 때 함께 기록합니다. [Runpod vLLM 배포](https://docs.runpod.io/serverless/vllm/get-started)
2. `fcoach-api`의 보호된 Preview 환경에 아래 서버 변수를 추가합니다. 실측에는 Preview와 운영의 Vercel 리전 및 함수 실행 설정을 맞춥니다. 모델 키는 Preview의 서버 환경 변수에 보관합니다. [Vercel 자동화 보호 인증](https://vercel.com/docs/deployment-protection/methods-to-bypass-deployment-protection/protection-bypass-automation)

| 환경 변수 | 테스트 설정 |
| --- | --- |
| `HABIT_LAB_SCOUT_MODEL_URL` | `https://api.runpod.ai/v2/<ENDPOINT_ID>/openai/v1` |
| `HABIT_LAB_SCOUT_MODEL_API_KEY` | GPU 공급자 API 키 |
| `HABIT_LAB_SCOUT_MODEL_NAME` | 기본값 `Qwen/Qwen3.5-4B` |
| `HABIT_LAB_SCOUT_BENCHMARK_KEY` | 이 테스트 전용 난수 키 |
| `HABIT_LAB_ENABLE_REMOTE_SCOUT_COACH` | 모델 부하만 측정할 때 `0`. 실제 코치 API의 Preview 확인까지 할 때 `1` |
| `HABIT_LAB_ENABLE_SQUAD_SCOUT` | 실제 코치 API의 Preview 확인까지 할 때 `1` |
| `REDIS_URL` | 실제 코치 API 테스트 시 Preview용 Redis. 최근 분석 및 비교·추천 대화 문맥은 30분 TTL |

원격 모델은 vLLM의 JSON 스키마 출력을 사용하고 Qwen의 추론 텍스트 생성을 끕니다. 운영 유저가 보낸 질문과 의도 분류에 필요한 후보 이름·지표 레이블 일부는 구성한 GPU 서버로 전달됩니다. 벤치마크는 고정된 테스트 질문과 가상 문맥만 전송합니다. [Qwen 호출 형식](https://huggingface.co/Qwen/Qwen3.5-4B), [vLLM 구조화 출력](https://docs.vllm.ai/en/stable/features/structured_outputs/)

### 부하 측정

실행 환경에 테스트 키와 Vercel 보호 우회 키를 비밀 변수로 설정한 뒤, `FCOACH_API_PREVIEW_URL`에 테스트할 Preview 주소를 지정해 실행합니다.

```bash
python3 scripts/benchmark_scout_coach.py \
  --base-url "$FCOACH_API_PREVIEW_URL" \
  --concurrency 1 4 8 16 32 --output /tmp/fcoach-qwen-benchmark.json
```

- 워커가 0대로 내려간 것을 공급자 콘솔에서 확인한 뒤 첫 요청을 측정합니다. 초기 타임아웃은 첫 요청 결과에 남기고, 단건 재확인에 성공하면 동시 요청 테스트를 계속합니다.
- 동시 요청 수별로 클라이언트 전체 시간, Vercel 처리 시간, GPU 서버 왕복의 성공 요청 p50·p95, 초당 성공 요청, 실패 유형, 질문 의도 일치율을 기록합니다. GPU 서버 왕복에는 네트워크와 공급자 쪽 대기가 포함됩니다. GPU 대기·실행·과금 시간은 공급자 지표와 같은 시간대로 대조합니다.
- 이 결과는 Vercel에서 원격 Qwen을 호출하는 구간의 성능입니다. 실제 코치 화면에서 선수 비교나 데이터센터 조회까지 걸리는 시간은 Preview의 정상 코치 경로에서 별도로 확인합니다. 설정한 동시 요청 수는 방문자 수와 별개입니다.
- 한 워커의 성능이 지연 목표를 벗어난 첫 구간을 찾고, 같은 조건에서 2워커로 재측정합니다. 유휴 후 첫 응답이 목표를 벗어날 때만 상시 워커 1대 비용과 비교합니다. 검증이 끝나면 테스트 키를 제거합니다.

## 8. 롤백 전략

- Web: Vercel에서 이전 배포로 즉시 롤백
- API: Vercel에서 직전 배포 Promote
- 데이터: SQLite 파일 백업본 기준 복구

## 9. 참고: `render.yaml`

- 루트 `render.yaml`은 상태 저장형 Python API 배포 구성을 검토할 때 참고하는 초안입니다.
- 현재 공개 서비스의 기준 문서는 이 배포 가이드이며, `render.yaml`은 기본 배포 경로로 간주하지 않습니다.
- Render 등 컨테이너 기반 환경에서 SQLite를 유지하려면 별도 persistent disk 또는 외부 DB 구성이 필요합니다.
