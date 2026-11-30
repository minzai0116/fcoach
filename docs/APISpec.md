# FCOACH API 명세

서버는 JSON을 주고받습니다. 운영 스키마와 최신 필드는 [OpenAPI](https://api.fcoach.fun/docs), 요청 모델은 [Pydantic 정의](../apps/api/app/models.py), 실제 경로는 [FastAPI 라우트](../apps/api/app/main.py)를 기준으로 확인합니다.

## 경기 조회와 분석

| 경로 | 입력과 결과 |
| --- | --- |
| `GET /health` | API 응답 여부를 확인합니다. |
| `GET /users/search` | `nickname`으로 구단주를 찾아 `ouid`, `nickname`, `source`를 반환합니다. 외부 인증·점검 오류와 조회 결과 없음은 구분합니다. |
| `GET /matches/recent` | `ouid`와 `match_type`으로 최근 경기 목록을 최대 100개 조회합니다. `items`에 경기 ID·날짜·상대·스코어·종료 유형이 들어가고 최신 동기화가 제한되면 `sync_warning`을 반환합니다. |
| `GET /matches/{match_id}/review` | `ouid`, `match_type`으로 해당 경기의 내 기록과 상대 기록을 확인합니다. |
| `GET /users/divisions` | `ouid`의 모드별 최고 등급을 조회합니다. |
| `POST /analysis/run` | 경기 표본의 지표·진단·교정안과 랭커 비교를 반환합니다. 공개 피드를 선택하면 저장된 설정을 함께 대조합니다. |
| `GET /analysis/progress/{progress_id}` | 같은 ID로 보낸 분석의 현재 단계·라벨·경과 시간을 조회합니다. |
| `POST /analysis/compare` | 사용자·모드에 속하는 두 경기 목록의 기간, 지표, 관측값 변화를 비교합니다. |
| `GET /analysis/latest`, `GET /actions/latest` | `ouid`, `match_type`, `window` 조건에 해당하는 마지막 저장 결과를 조회합니다. 구버전 실험 경로는 기존 호출용으로 지원합니다. |

### 분석 표본과 응답

- `/analysis/run`은 `ouid`와 `nickname` 중 하나, `match_type`을 받습니다. `match_type: 0`은 공식경기 50과 공식 친선 60의 최신 최대 30경기를 합치며 몰수승·몰수패를 포함합니다. `50`, `52`, `60`을 직접 지정하면 모드별 조건을 적용합니다.
- 개별 모드는 `start_match_id`·`end_match_id`를 양끝 포함 기준으로 적용합니다. `window`는 5·10·30 또는 `null`이고, `null`은 선택 구간 전부를 뜻합니다. 종료 유형을 따로 지정할 수 있고, 기본값은 정상 종료만 포함합니다. 선택 조건에 맞는 표본이 없거나 범위가 잘못됐으면 400을 반환합니다. 조회할 경기 기록 자체가 없으면 404를 반환합니다.
- 응답의 `sample_selection`에는 실제 선택 표본이 들어갑니다. `metrics`·`issues`·`actions`가 분석 요약을, `coaching`이 팀·선수별 지표·플레이 제안·선택 피드 대조를 제공합니다. `scout_coach_analysis`는 COACH톡에서 해당 분석을 참조할 때 쓰는 키입니다.
- `/analysis/compare`는 `ouid`·`match_type`·`before_match_ids`·`after_match_ids`를 받습니다. 각 목록은 1~200경기이며 중복·두 구간의 겹침·사용자나 모드가 다른 경기 ID는 거부합니다. 응답의 `before`·`after`는 실제 포함 표본을, `metrics`는 전후 값·분모·변화량을 보여줍니다. 세부 집계는 [비교·집계 방식](comparison-methods.md)에 정리했습니다.

## 공개 피드와 스쿼드 보강

| 경로 | 입력과 결과 |
| --- | --- |
| `GET /squad-feeds` | `nickname`, `page`로 정확히 일치하는 작성자의 공개 피드를 찾습니다. `items`, `page`, `has_more`, `fetched_at`을 반환합니다. |
| `GET /squad-feeds/{feed_id}` | 선발 카드, 팀·개인 전술, 특성, 훈련코치, 참여도의 저장값을 정규화합니다. |
| `GET /squad-feeds/{feed_id}/scout` | 선택한 피드의 선수 정보를 반환합니다. 특정 카드를 지정하는 경우 `sp_id`와 `grade`를 함께 보냅니다. |
| `GET /squad-feeds/{feed_id}/replacements` | `sp_id`, `position`으로 대체 후보를 찾습니다. `budget_bp`, `priority`, `keep_feature`, 강화 옵션을 지정할 수 있습니다. |
| `GET /scout-cards/{sp_id}` | 카드의 기준가·능력치·급여·특성 등 상세를 확인합니다. |

분석 요청의 `squad_feed_id`로 피드를 연결합니다. `coaching.squad_feed`는 스냅샷, 작성자·모드 대조 상태 및 선수별 연결 결과를 반환합니다. 저장값은 `present`, 미설정은 `unset`, 미제공은 `missing`, 값 오류는 `invalid`로 표시합니다. 과거 경기 사용 확인 여부는 `historical_use_verified`를 확인합니다.

## COACH톡

`POST /scout-coach`에 `message`를 보냅니다. 분석과 피드를 사용할 때는 `analysis`에 분석 키, `feed_id`에 공개 피드 ID를 전달합니다. 스쿼드 보강에서 선택한 후보를 설명할 때는 후보 문맥 키를 `context`에 보냅니다.

첫 요청

```json
{"message":"442 역습 전술 추천해줘"}
```

이어 묻기 요청. 앞 응답의 `conversation` 값을 사용합니다.

```json
{"message":"그럼 크로스 위주로는?","conversation":"<직전 응답의 32자리 키>"}
```

- `answer`, `sources`, `conversation`을 공통으로 반환하고, 질문에 따라 전술·카드·웹샵·보강 데이터 등을 추가합니다.
- 확인된 FSL 팀 전술은 `formation_tactics`, 공식 가이드 기반 대안은 `coach_tactics`에 들어갑니다. 크로스 응답의 `tactics`에는 팀 설정과 개인 전술, 적용 후 볼 지표와 `fsl_reference` 또는 `coach_settings`가 들어갑니다.
- 대화 키는 최근 주제의 조건을 이어 쓸 때 사용합니다. 답변이 새 키를 반환하면 교체하고, `null`이면 지웁니다. 요청에서 “새 질문”으로 시작하면 기존 조건 없이 처리합니다.
- 유효한 대화 키가 있어도 질문이 새 포메이션을 명시하면 새 포메이션을 사용합니다.

## 공격진 추천

| 경로 | 입력과 결과 |
| --- | --- |
| `GET /attack-scout/team-colors`, `GET /attack-scout/traits` | UI에서 선택할 수 있는 팀컬러와 특성 목록을 반환합니다. |
| `GET /attack-scout/recommend` | `budget_bp`는 정수 문자열입니다. `formation`, `grade`, `max_grade`, `trait_code`, `preferred_trait`, `team_color_id` 또는 `all_colors`로 조건을 지정합니다. |
| `GET /attack-scout/searches/{search_id}` | 전체 팀컬러 검색의 처리 건수와 결과를 조회합니다. `status`는 `searching`, `complete`, `failed`로 바뀌며 만료된 검색 ID는 404를 반환합니다. |

요청 오류는 읽을 수 있는 `detail`을 반환합니다. 요청이 몰리면 429, 데이터 제공처 또는 모델 장애는 503을 받을 수 있습니다. `Retry-After`가 있으면 해당 대기 시간을 사용합니다.

## 이용 집계

`POST /events/track`은 허용된 운영 Origin의 익명 이용 이벤트를 수집합니다. `GET /events/summary`는 관리자 설정과 키가 있을 때 집계 결과를 반환합니다. 완료·실패 이벤트와 개인정보 제외 규칙은 [이용 집계 기준](analytics-measurement.md)을 참고하세요.
