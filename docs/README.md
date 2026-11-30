# FCOACH 개발 문서

## 처음 보는 개발자

| 문서 | 다루는 내용 |
| --- | --- |
| [서비스 기능](PRD.md) | 현재 기능, 주요 이용 흐름, 데이터로 판단할 수 있는 범위 |
| [시스템 구조](architecture.md) | 웹·API·Redis·모델의 관계와 주요 코드 위치 |
| [화면 흐름](UIWireframe.md) | PC와 모바일에서 경기 분석, COACH톡, 공격진 추천을 이용하는 방법 |
| [로컬 실행](../README.md#로컬-실행) | 개발 환경 설치, 실행, 자동 테스트 |

## API와 지표

| 문서 | 다루는 내용 |
| --- | --- |
| [API 명세](APISpec.md) | 분석, 공개 피드, COACH톡, 공격진 검색의 요청·응답 |
| [데이터 명세](DataSpec.md) | 원천별 데이터 범위, SQLite와 Redis의 저장 역할, 보관 기준 |
| [비교·집계 방식](comparison-methods.md) | 팀·선수·랭커 지표와 경기 추이 계산 |
| [이용 집계 기준](analytics-measurement.md) | 익명 이벤트의 집계 범위와 완료·실패 정의 |

## 배포와 운영

- [배포 가이드](DEPLOYMENT.md)에서 배포 순서, 운영 확인, 롤백 절차를 확인합니다.
- [모델 및 갱신 작업](model-operations.md)에서 맥미니 모델, Cloudflare 연결, 데이터 발행 작업을 확인합니다.
- [분석 조회 성능 설정](analysis-performance.md)에서 Nexon 호출 수·동시성·캐시를 조정할 때 확인할 지표를 찾을 수 있습니다.
