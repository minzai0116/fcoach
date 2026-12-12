"use client";

import { useState } from "react";
import styles from "./SquadScoutPanel.module.css";

export function ScoutQuestionExamples({ hasFeed, hasAnalysis, hasCandidates, busy, initiallyOpen, onSelect }: {
  hasFeed: boolean;
  hasAnalysis: boolean;
  hasCandidates: boolean;
  busy: boolean;
  initiallyOpen: boolean;
  onSelect: (question: string) => void;
}) {
  const [category, setCategory] = useState(0);
  const groups = [
    { label: "선수·스쿼드", examples: [
      ["선발 11명 구성", "550억 레알 4222, 총급여 315 이하, 침투 위주로 스쿼드 짜줘"],
      ["카드 비교", "모먼트 반바 금카랑 26FSL 반바 10카 중 뭐 씀?"],
      ["여러 선수 비교", "유벤 원톱 10억 이하, 앙리·러시·오펜다 중 누가 좋아?"],
      ["투톱 조합 비교", "밀라노 FC에서 침투 위주 투톱, 셰우·호돈·카카 중 두 명 골라줘. 100억 이하, 급여 70 이하"],
      ["공격수 한 명 추천", "30억 이하 마무리 좋은 공격수 추천좀"],
      ["공격진 추천", "4123 금카 공격진 100억 이하, 전체 팀컬러에서 스스두심 우선으로 짜줘"],
      ["팀컬러 고르기", "4123 공격진 100억 이하로 팀컬러 추천해줘. 레알은 빼고"],
      ["크로스에 맞는 팀컬러", "구단가치 600억, 42211 크로스 위주. 양쪽 윙 약발 4 이상에 두심스스 되는 팀 어디가 좋아?"],
      ...(hasAnalysis ? [["내 플레이에 맞는 공격수", "내 플레이스타일에 어울리는 원톱 추천해줘. 20억 이하"]] : []),
      ...(hasFeed ? [["내 스쿼드 보강", "내 왼쪽 윙 보강 30억, 특성 팀컬러 바꿔도 돼"]] : []),
      ...(hasCandidates ? [["교체 조건 바꾸기", "특성 팀컬러 변경 허용으로 다시 찾기"]] : []),
    ] },
    { label: "전술·훈련", examples: [
      ["FSL 전술 추천", "4222 뚝배기 세팅 추천해줘"],
      ["훈련코치 추천", "랭커 수미 훈코 뭐 씀?"],
      ["훈련코치 효과", "티키타카 훈코 언제 발동해?"],
      ["포메이션 비교", "4141이랑 4123 비교해줘"],
    ] },
    { label: "웹샵·쿠폰", examples: [
      ["보유 FC로 비교", "5500FC로 뭐 삼?"],
      ["현금 예산으로 비교", "30만 원이면 패키지, 열쇠 상점, 빠칭코 중 뭐가 좋아?"],
      ["장바구니 최소 충전액", "쓸돌 장바구니 계산"],
      ["목표 BP로 예산 계산", "50억 BP 필요한데 얼마 현질해야 해?"],
      ["쓸돌 진행 횟수 반영", "쓸돌 20회 이미 진행했어"],
      ["쿠폰 받는 곳", "30% 수쿠 어디서 얻어?"],
    ] },
    { label: "경기·업데이트", examples: [
      ...(hasAnalysis ? [
        ["내 경기 코칭", "최근 경기 랭커 대비 강점과 보완점을 종합 코칭해줘"],
        ["내 전술 보완", "내 포메이션에서 다음 경기부터 바꿔볼 전술을 추천해줘"],
      ] : []),
      ["최근 패치", "최근 패치 내용 알려줘"],
      ["특성 패치", "스스 최근 패치에서 뭐가 바뀌었어?"],
    ] },
  ];

  return <details className={styles.morePrompts} open={initiallyOpen}>
    <summary>다른 질문 예시</summary>
    <div className={styles.questionExamples}>
      <div className={styles.exampleCategories} role="group" aria-label="질문 유형">
        {groups.map(({ label }, index) => <button key={label} type="button" aria-pressed={index === category}
          onClick={() => setCategory(index)}>{label}</button>)}
      </div>
      <div className={styles.promptCards}>
        {groups[category].examples.map(([label, question]) => <button key={label} type="button" disabled={busy}
          onClick={() => onSelect(question)}>
          <strong>{label}</strong><small>{question}</small><span aria-hidden="true">↗</span>
        </button>)}
      </div>
    </div>
  </details>;
}
