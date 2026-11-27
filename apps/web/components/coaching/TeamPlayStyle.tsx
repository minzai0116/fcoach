import type { PlayStyle } from "../../types/analysis";

const STYLE_ART = "https://file.nexon.com/NxFile/Download/FileDownloader.aspx?oidFile=5341362771168592054";
const iconPosition = { left: "-139px -40px", right: "-232px -40px", second: "-94px -40px", control: "-140px -174px", tiki: "-45px -174px" };
export function TeamPlayStyle({ style }: { style: PlayStyle }) {
  const scope = [style.official ? `공식 ${style.official}경기` : "", style.friendly ? `친선 ${style.friendly}경기` : ""].filter(Boolean).join(" · ");
  return <section className="team-tier-card team-play-style" aria-label="플레이스타일">
    <div className="team-tier-card-top">
      <span>플레이스타일</span>
      {style.id && <span className="team-play-style-icon" aria-hidden="true" style={{ backgroundImage: `url("${STYLE_ART}")`, backgroundPosition: iconPosition[style.id] }} />}
    </div>
    <strong>{style.title ?? (style.status === "insufficient" ? "기록 부족" : "뚜렷한 유형 없음")}</strong>
    <small>{scope || "완료 경기 0경기"}{style.status === "insufficient" && " · 완료 5경기부터"}</small>
  </section>;
}
