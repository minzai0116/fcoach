import { COACH_CHAT_NAME, COACH_QUESTION_SHARING } from "../../lib/uiConstants";
import { SUPPORT_EMAIL } from "../../lib/serviceContact";

export default function PrivacyPage() {
  return (
    <main className="container grid">
      <section className="panel">
        <h1 className="title">개인정보처리방침</h1>
        <p className="muted">최종 업데이트 2026-12-29 (KST)</p>
      </section>

      <section className="panel">
        <h2 className="section-title">1. 수집 항목 및 방식</h2>
        <ul className="list">
          <li>경기 분석 요청 시 FC 온라인 감독명을 받고, 넥슨에서 구단주 식별자(OUID), 경기·선수 통계와 사용자가 연결한 공개 스쿼드 피드의 설정을 조회합니다.</li>
          <li>구단을 검색하면 공식경기 1대1 월말 결산을 위해 구단주 식별자와 해당 구단의 공개 경기 기록을 이용합니다.</li>
          <li>{COACH_CHAT_NAME}은 사용자가 입력한 질문과 연결한 공개 피드·경기 지표 중 답변에 필요한 내용을 처리합니다.</li>
          {COACH_QUESTION_SHARING && <li>답변 개선을 위해 질문 유형과 처리 결과를 날짜별 건수로 집계하고, {COACH_CHAT_NAME}에서 보낸 질문의 내용을 보관합니다. 질문 입력창 아래에 공유 목적을 안내합니다.</li>}
          <li>운영 사이트에서는 페이지 경로, 유입 주소의 출처, 기능 사용·완료·실패 기록과 오류 유형을 집계합니다. 같은 브라우저의 재방문을 구분하기 위해 서비스가 생성한 브라우저·세션 식별자를 사용합니다.</li>
          <li>보안과 서비스 안정성을 위해 요청 제한에 접속 IP를 사용하고, 오류와 응답 성능을 운영 로그로 확인합니다.</li>
        </ul>
      </section>

      <section className="panel">
        <h2 className="section-title">2. 처리 목적</h2>
        <ul className="list">
          <li>전술 코칭 리포트 생성 및 최근 경기 추이 제공</li>
          <li>공식경기 1대1 월별 기록 집계 및 매월 28일부터 다음 달 2일까지의 결산 제공</li>
          <li>랭커 비교/선수 리포트/전술 코칭 제공</li>
          <li>방문과 기능 이용 현황 집계, 요청 제한, 운영 오류 확인 및 서비스 개선</li>
        </ul>
      </section>

      <section className="panel">
        <h2 className="section-title">3. 보관 기간 및 파기</h2>
        <ul className="list">
          <li>넥슨 경기 원본·감독명 조회 자료와 분석·코칭 상세는 최대 30일을 기준으로 정리합니다.</li>
          <li>월말 결산용 일별 합계는 마지막 집계일부터 180일을 기준으로 정리하며, 운영 Redis의 월별 결산은 다음 달 3일 0시에 만료됩니다. 매월 28일부터 다음 달 2일까지 자동으로 집계하기 위해 검색된 구단의 식별자를 보관하며, 삭제는 아래 문의처로 요청할 수 있습니다.</li>
          <li>{COACH_CHAT_NAME}의 후속 질문에 필요한 대화 문맥과 최근 분석 참조 정보는 각 저장 시점부터 최대 30분 동안 사용합니다.</li>
          {COACH_QUESTION_SHARING && <li>질문 내용은 운영자 맥미니에 보관하며, 알려진 연락처 형식 등은 가립니다. 7일이 지난 질문은 매시간 삭제하고, 날짜별 질문 유형·처리 결과 건수는 최근 30일을 보관합니다. 질문 개선 기록에는 접속 IP나 스쿼드 식별자를 함께 저장하지 않습니다.</li>}
          <li>서비스의 Redis 이용 집계는 시간 단위로 저장하며 각 집계 키의 마지막 기록부터 45일 후 자동 만료됩니다. 임시 SQLite에도 이용 이벤트가 기록되며, 해당 저장 공간이 초기화되면 지워집니다.</li>
          <li>외부 페이지뷰 집계의 조회·보관 기준은 각 제공자의 정책을 따릅니다. <a href="https://vercel.com/docs/analytics/limits-and-pricing#what-is-the-reporting-window">Vercel Web Analytics 집계 기간 안내</a></li>
          <li>데이터 삭제 요청을 받으면 본인 확인과 처리 범위 확인을 거쳐 대상 자료를 삭제합니다.</li>
          <li>법령상 보존 의무가 있는 경우 해당 기간 동안 별도 보관할 수 있습니다.</li>
        </ul>
      </section>

      <section className="panel">
        <h2 className="section-title">4. 외부 서비스로 전달하는 정보</h2>
        <ul className="list">
          <li>넥슨에는 사용자 요청에 따라 감독명·구단주 식별자·경기 ID 등 조회에 필요한 값을 보냅니다. 페이지뷰 집계에는 페이지 경로, 도메인, 유입 출처, 화면 크기를 별도로 전송합니다.</li>
          <li>Vercel은 웹과 API를 호스팅합니다. Vercel Web Analytics에는 쿼리와 해시를 제거한 페이지뷰가 전달됩니다. 유입 출처와 기기 등 집계 항목은 <a href="https://vercel.com/docs/analytics/privacy-policy">Vercel Web Analytics 개인정보 안내</a>에서 확인할 수 있습니다.</li>
          <li>모델 처리에 필요한 질문·문맥과 월말 결산 수집에 필요한 구단주 식별자는 용도에 따라 Vercel API와 Cloudflare를 거쳐 FCOACH가 운영하는 서버로 전달됩니다.</li>
          {COACH_QUESTION_SHARING && <li>보낸 질문과 질문 유형·처리 결과는 Vercel API와 Cloudflare를 통해 운영자 맥미니로 전달되며, 개선용 기록은 맥미니에 보관합니다.</li>}
          <li>Upstash Redis를 통해 이어 묻기 문맥, 이용 집계, 월말 결산 대상 구단의 식별자와 월별 결산을 보관합니다.</li>
        </ul>
      </section>

      <section className="panel">
        <h2 className="section-title">5. 브라우저 저장소와 이용자 권리</h2>
        <p className="muted">
          브라우저 식별자, 첫·마지막 방문 시각, 마지막 방문 집계 날짜는 사이트 저장소를 지울 때까지 브라우저에 남습니다. 세션 식별자는 브라우저의 탭 세션 동안 보관합니다. 브라우저 설정에서 FCOACH의 사이트 데이터를 삭제할 수 있습니다.
        </p>
        <p className="muted">데이터 열람·정정·삭제는 아래 문의처로 요청할 수 있으며, 운영자는 본인 확인 후 처리합니다.</p>
      </section>

      <section className="panel">
        <h2 className="section-title">6. 문의처</h2>
        <p className="muted">개인정보 문의: <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a></p>
      </section>
    </main>
  );
}
