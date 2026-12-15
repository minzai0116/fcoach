"use client";

import { COACH_CHAT_NAME } from "../../lib/uiConstants";

type GuideScreenProps = {
  hasAnalysis: boolean;
  onStartSearch: () => void;
  onOpenPlayers: () => void;
  onOpenActions: () => void;
  onOpenTracking: () => void;
  scout?: {
    hasFeed: boolean;
    onAskExample: (message: string) => void;
    onOpenAttack: () => void;
  };
};

const COMPARISON_EXAMPLE = "26FSL 호돈 8강 vs UC 카카 8강, 공격수로 비교해줘.";
const FEATURES = [
  { title: "팀 분석", body: "영역 점수를 눌러 세부 지표를 보세요. 슈팅·도움 지도에서 구역을 누르면 해당 장면을 볼 수 있어요." },
  { title: "선수 분석", body: "포메이션에서 선수를 고르면 경기 기록이 나와요. ‘선수 비교’에서는 두 선수의 기록을 나란히 볼 수 있어요." },
  { title: "경기별 분석", body: "한 경기를 골라 득점, 상대 등급, 컨트롤러와 지표 차이를 확인하세요." },
  { title: "맞춤 코칭", body: "다음 경기에서 먼저 해볼 플레이 한 가지와 경기 후 확인할 지표를 볼 수 있어요." },
  { title: "경기 추이", body: "기준 경기를 고르면 그 경기부터를 변경 후로 집계해요. 보려는 영역을 골라 비교 이미지를 저장할 수 있어요." },
  { title: "랭커 비교", body: "내 최근 경기의 패스·슈팅·수비 지표를 랭커 평균과 비교하고, 차이가 큰 항목부터 확인해요." },
];
export function GuideScreen({ hasAnalysis, onStartSearch, onOpenPlayers, onOpenActions, onOpenTracking, scout }: GuideScreenProps) {
  return <section className="grid guide-current">
    <article className="panel guide-hero">
      <h2 className="section-title">이용 방법</h2>
      <p>구단주명을 입력하고 <strong>경기 조회</strong>를 누르세요. 최근 경기 목록에서 <strong>경기 분석 보기</strong>를 누르면 공식경기·공식 친선 최근 30경기를 분석해요.</p>
      <p>저장한 스쿼드와 전술도 보려면 분석 전에 공개 피드를 선택하세요.</p>
      <div className="button-row"><button className="btn" onClick={onStartSearch}>경기 검색</button>{hasAnalysis && <button className="btn secondary" onClick={onOpenTracking}>경기 추이 보기</button>}</div>
    </article>
    {scout && <article className="panel">
      <h3 className="section-title">질문하고 선수 찾기</h3>
      <div className="guide-feature-grid guide-tools-grid">
        <section>
          <h4>{COACH_CHAT_NAME}</h4>
          <p>경기 분석 없이도 선수 비교, FSL 전술, 훈련 코치, 웹샵 상품을 질문할 수 있어요. 선수 비교 뒤에는 ‘그럼 둘 다 10강이면?’처럼 이어서 물어보세요.</p>
          <button type="button" className="btn secondary" onClick={() => scout.onAskExample(COMPARISON_EXAMPLE)}>선수 비교 질문 써보기</button>
        </section>
        <section>
          <h4>공격진 추천</h4>
          <p>포메이션, 공격진 전체 예산, 강화 범위, 특성을 고르세요. 비주류 조합도 보려면 ‘전체 소속 팀컬러’를 선택하세요. 카드에서 주발·약발과 고유·장착 특성을 확인할 수 있어요.</p>
          <button type="button" className="btn secondary" onClick={scout.onOpenAttack}>공격진 추천 열기</button>
        </section>
        <section>
          <h4>스쿼드 보강</h4>
          <p>공개 피드를 연결해 분석한 뒤 <strong>선수 분석 → 스쿼드 보강</strong>에서 교체할 선수를 고르세요. 구매 예산을 비우면 현재 카드 시세를 기준으로 후보를 찾고, 교체 후 급여·능력치·팀컬러 변화를 비교해요.</p>
          <button type="button" className="btn secondary" onClick={scout.hasFeed ? onOpenPlayers : onStartSearch}>{scout.hasFeed ? "선수 분석 열기" : "공개 피드 연결 시작"}</button>
        </section>
      </div>
    </article>}
    <article className="panel">
      <div className="coaching-section-heading"><h3 className="section-title">화면별 기능</h3>{hasAnalysis && <div className="button-row"><button className="btn secondary" onClick={onOpenPlayers}>선수 분석 보기</button><button className="btn secondary" onClick={onOpenActions}>맞춤 코칭 보기</button></div>}</div>
      <div className="guide-feature-grid">{FEATURES.map(item => <section key={item.title}><h4>{item.title}</h4><p>{item.body}</p></section>)}</div>
    </article>
    <article className="panel guide-faq"><h3 className="section-title">자주 묻는 질문</h3>
      <details><summary>점수는 어떻게 계산하나요?</summary><p>종합은 패스·슈팅·수비·드리블·경합을 반영합니다. 슈팅은 성공률과 실제 득점 생산을 함께 보고, 파울·오프사이드는 경기 운영에서 따로 보여줍니다. 성공률에는 몰수 경기 기록도 포함하며, 경기당 횟수 점수는 정상 종료 경기끼리 비교합니다. 티어나 상대 수준을 보정한 실력 등급은 아닙니다.</p></details>
      <details><summary>휴대폰 사진함에 어떻게 저장하나요?</summary><p>저장 미리보기에서 ‘이미지 다운로드’를 누르세요. 휴대폰에서는 미리보기 이미지를 길게 눌러 사진에 저장할 수도 있습니다.</p></details>
      <details><summary>공개 피드는 어떻게 연결하나요?</summary><p>스쿼드메이커에서 피드를 공개 공유한 뒤, 경기 검색에서 ‘공개 피드 찾기’를 누르세요. 연결한 피드의 전술과 선수 설정은 선수 분석에서 확인할 수 있어요.</p></details>
      <details><summary>비교 색상은 무엇을 뜻하나요?</summary><p>선수 비교는 첫 번째 선수 파랑, 두 번째 선수 보라로 고정합니다. 랭커·상대 비교는 파랑이 앞선 방향, 빨강이 낮은 방향입니다. 사용 비중·거리 같은 참고 기록은 중립색입니다.</p></details>
      <details><summary>몰수 경기도 분석되나요?</summary><p>승패와 중단 전까지 남은 슈팅·패스·선수 기록을 포함합니다. 실제 득점은 몰수 처리로 부여된 최종 점수와 구분하며, 없는 기록이나 경기 시간을 추정하지 않습니다.</p></details>
      <details><summary>감독명을 검색해도 경기가 나오지 않아요.</summary><p>감독명과 최근 경기 내역을 확인하세요. 연결 실패·점검·호출 제한이 표시되면 잠시 후 다시 조회하세요.</p></details>
    </article>
  </section>;
}
