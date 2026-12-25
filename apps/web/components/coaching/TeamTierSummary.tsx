"use client";
import { useEffect, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { currentTierLabel, tierDateLabel, TIER_UPDATE_NOTE, type UserDivisions } from "../../lib/userDivisions";
import type { PlayStyle } from "../../types/analysis";
import { TeamPlayStyle } from "./TeamPlayStyle";

export function TeamTierSummary({ ouid, playStyle }: { ouid: string; playStyle?: PlayStyle }) {
  const [state, setState] = useState<{ouid: string; data: UserDivisions | null} | null>(null);
  useEffect(() => {
    let active = true;
    requestApi<UserDivisions>(`/users/divisions?ouid=${encodeURIComponent(ouid)}`).then(data => {
      if (active) setState({ouid, data});
    }).catch(() => { if (active) setState({ouid, data: null}); });
    return () => { active = false; };
  }, [ouid]);
  const loaded = state?.ouid === ouid;
  const data = loaded ? state.data : null;
  return <aside className="team-tier-summary" data-play-style={!!playStyle} aria-label={playStyle ? "티어와 플레이스타일" : "1대1 공식경기 티어"} aria-busy={!loaded}>
    {([['current', '최근 경기 티어'], ['highest', '역대 최고 티어']] as const).map(([key, label]) => {
      const tier = data?.[key];
      const date = tier?.name ? tierDateLabel(tier.as_of, key === 'current' ? 'time' : 'day') : '';
      return <div className={`team-tier-card tier-${key}`} key={key}>
        <div className="team-tier-card-top"><span>{label}</span>{tier?.icon_url && <img src={tier.icon_url} alt="" width={52} height={52} decoding="async" onError={event => { event.currentTarget.hidden = true; }} />}</div>
        <strong>{!loaded ? "조회 중…" : key === 'current' ? currentTierLabel(tier) : tier?.name ?? "확인 안 됨"}</strong>
        <small>{key === 'current'
          ? <>이번 시즌 1대1{date && <><br />{date} 경기</>}</>
          : <>1대1 공식경기{date ? ` · ${date} 달성` : ''}<br />{TIER_UPDATE_NOTE}</>}</small>
      </div>;
    })}
    {playStyle && <TeamPlayStyle style={playStyle} />}
  </aside>;
}
