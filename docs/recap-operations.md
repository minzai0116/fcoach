# 월말 결산 수집 경로

저장된 결과가 있으면 API에서 바로 돌려줍니다. 새 요청은 Redis 큐에 남긴 뒤 기존 비공개 전달 채널의 `/internal/season-recap/request`로 맥미니에 알립니다. 웹에는 전달 채널의 주소나 인증 값을 제공하지 않습니다.

맥미니의 기존 `coach_feedback.py serve` 수신기는 별도 `recap_receiver` 모듈에서 같은 구단·집계 주기의 요청을 합칩니다. 최대 2개를 동시에 처리하고 대기 작업은 최대 16개로 제한합니다. 별도 폴링 작업을 추가하지 않으며 질문 기록 DB에 이 작업을 저장하지 않습니다.

수신기의 상태 디렉터리와 같은 상위 폴더에 기존 `ranker-publish-key`가 있을 때만 즉시 수집을 켭니다. 수집 데이터는 그 상위 폴더의 `season-recap` 디렉터리를 사용합니다. 임시 수신기를 운영할 때는 전용 상태 폴더와 키를 사용합니다.

수집 수·처리 단계는 인증된 `/internal/season-recap/progress`, 완성된 결과는 기존 `/internal/season-recap/snapshot`으로 발행합니다. 최근 30일 일별 집계와 구단별 파일 잠금은 정기 수집과 공유합니다. 즉시 호출이 실패하거나 대기열이 가득 차면 기존 분 단위 정기 수집이 재시도합니다.

배포에는 API·웹 외에 기존 Cloudflare 전달 Worker와 맥미니 수신기도 함께 반영해야 합니다. Worker의 `COACH_FEEDBACK` VPC Service와 기존 인증 설정을 유지합니다. Vercel의 기존 `HABIT_LAB_COACH_FEEDBACK_URL`·`HABIT_LAB_COACH_FEEDBACK_KEY` 설정을 사용하며 새 비밀값을 만들지 않습니다.

검증은 기존 질문 수신 경로, 새 수집 요청의 인증·본문 제한, 중복·동시 작업 제한, 진행 상태와 결과 발행, 호출 실패 시 정기 수집 유지, 웹의 실제 수집 수와 경과 시간 표시를 포함합니다.
