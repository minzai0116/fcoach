"use client";

import { useEffect, useRef, useState } from "react";
import { requestApi } from "../../lib/apiClient";
import { priceText } from "../../lib/formatScoutPrice";
import { documentFromReply, readSavedSquads, writeSavedSquads,
  type SavedSquad, type SquadDocument, type SquadReply } from "../../lib/squadStorage";
import { ScoutSquadPitch, type SquadPlayer } from "./ScoutSquadPitch";
import type { SquadEdit } from "./SquadCardPicker";
import { PlayerPortrait } from "../player/PlayerPortrait";
import styles from "./SquadWorkspace.module.css";

const formations = ["4-2-2-2", "4-2-2-1-1", "4-2-3-1", "4-1-2-3", "4-3-3", "4-4-2", "4-1-2-1-2", "4-3-1-2", "4-3-2-1", "4-2-4", "4-5-1", "4-1-4-1", "3-4-3", "3-5-2", "3-4-2-1", "3-4-1-2", "3-1-4-2", "5-2-3", "5-3-2", "5-4-1", "5-2-1-2", "5-2-2-1"];
const styleOptions = [{ value: "balanced", label: "밸런스" }, { value: "runs", label: "침투·역습" },
  { value: "cross", label: "크로스" }, { value: "possession", label: "짧은 패스·점유" }, { value: "press", label: "압박·수비" }];
const savedTime = new Intl.DateTimeFormat("ko-KR", { month: "long", day: "numeric" });

function EmptyPitch({ formation }: { formation: string }) {
  return <div className={styles.emptyPreview} aria-hidden="true">
    <span className={styles.previewLabel}>YOUR NEXT XI</span>
    <h3>다음 스쿼드,<br />함께 만들어볼까요?</h3>
    <div className={styles.miniPitch}>
      {[...formation.split("-").reverse().map(Number), 1].map((count, line) => <div key={line} className={styles.previewLine}>
        {Array.from({ length: count }, (_, index) => <i key={index}><span>+</span></i>)}
      </div>)}
    </div>
    <p>선수 구성부터 강화·급여까지.<br />마음에 드는 조합을 골라 보관하세요.</p>
  </div>;
}

export function SquadWorkspace({ active, document, onChange, onNew, onBack, externalBusy, onBusyChange, storageError }: {
  active: boolean; document?: SquadDocument; onChange: (document: SquadDocument) => void;
  onNew: () => void; onBack: () => void; externalBusy: boolean; onBusyChange: (busy: boolean) => void; storageError: string;
}) {
  const [saved, setSaved] = useState<SavedSquad[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [warning, setWarning] = useState("");
  const [deleteId, setDeleteId] = useState("");
  const [name, setName] = useState("");
  const [team, setTeam] = useState("레알 마드리드");
  const [budget, setBudget] = useState("40");
  const [formation, setFormation] = useState("4-2-2-2");
  const [salary, setSalary] = useState("315");
  const [style, setStyle] = useState("balanced");
  const [include, setInclude] = useState("");
  const [exclude, setExclude] = useState("");
  const [allEleven, setAllEleven] = useState(false);
  const [trait, setTrait] = useState("");
  const [colors, setColors] = useState<Array<{ id: number; name: string }>>([]);
  const sequence = useRef(0);
  const locked = busy || externalBusy;

  useEffect(() => {
    try { const result = readSavedSquads(window.localStorage); setSaved(result.items); setWarning(result.warning); }
    catch { setWarning("이 브라우저에서 저장 공간에 접근하지 못했어요."); }
    setLoaded(true);
  }, []);
  useEffect(() => { onBusyChange(busy); }, [busy, onBusyChange]);
  useEffect(() => { setName(document?.name ?? ""); setError(""); setNotice(""); }, [document?.id]);
  useEffect(() => {
    if (!active || colors.length) return;
    let alive = true;
    void requestApi<{ colors?: Array<{ id: number; name: string }>; team_colors?: Array<{ id: number; name: string }> }>("/attack-scout/team-colors")
      .then(result => { if (alive) setColors(result.colors ?? result.team_colors ?? []); }).catch(() => undefined);
    return () => { alive = false; };
  }, [active, colors.length]);
  useEffect(() => {
    if (active && !externalBusy && document && !document.conversation) void restore(document);
    // A restored session changes the conversation and prevents repeated requests.
  }, [active, externalBusy, document?.id, document?.conversation]);
  useEffect(() => () => { sequence.current += 1; }, []);

  async function update(path: string, body: unknown, current?: SquadDocument) {
    if (externalBusy) return false;
    const ticket = ++sequence.current;
    setBusy(true); setError(""); setNotice("");
    try {
      const reply = await requestApi<SquadReply>(path, { method: "POST", body: JSON.stringify(body) }, { timeoutMs: 115_000 });
      if (ticket !== sequence.current) return false;
      const next = documentFromReply(reply);
      if (!next) throw new Error(reply.answer || "스쿼드 구성을 확인하지 못했어요. 팀컬러와 예산을 다시 확인해주세요.");
      onChange(current ? { ...next, id: current.id, name: current.name, question: current.question } : next);
      return true;
    } catch (failure) {
      if (ticket === sequence.current) setError(failure instanceof Error ? failure.message : "스쿼드를 불러오지 못했어요.");
      return false;
    } finally { if (ticket === sequence.current) setBusy(false); }
  }

  function restore(current: SquadDocument) {
    return update("/scout-coach/squad-restore", current.draft, current);
  }
  function change(message: string) {
    if (!document?.conversation || locked) return;
    void update("/scout-coach", { message, conversation: document.conversation, option_update: true, share_question: false }, document);
  }
  async function edit(action: SquadEdit) {
    if (!document?.conversation || locked) return false;
    return update("/scout-coach/squad-edit", { ...action, conversation: document.conversation }, document);
  }

  function save(copy = false) {
    if (!document || !name.trim() || !loaded) return;
    setError(""); setNotice("");
    const item: SavedSquad = { ...document, id: copy ? crypto.randomUUID() : document.id,
      name: name.trim().slice(0, 60), savedAt: new Date().toISOString() };
    const next = [item, ...saved.filter(value => value.id !== item.id)];
    try {
      writeSavedSquads(window.localStorage, next);
      setSaved(next); onChange(item); setNotice("이 브라우저에 저장했어요."); setWarning("");
    } catch (failure) { setError(failure instanceof Error ? failure.message : "저장하지 못했어요."); }
  }
  function remove(id: string) {
    setError(""); setNotice("");
    const next = saved.filter(item => item.id !== id);
    try { writeSavedSquads(window.localStorage, next); setSaved(next); setDeleteId(""); setNotice("저장한 스쿼드를 삭제했어요."); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "삭제하지 못했어요."); }
  }
  async function recommend() {
    if (locked) return;
    const amount = Number(budget), cap = Number(salary);
    if (!Number.isFinite(amount) || amount <= 0 || !Number.isSafeInteger(amount * 100_000_000)) {
      setError("전체 예산을 억 BP 단위로 입력해주세요."); return;
    }
    if (!Number.isInteger(cap) || cap < 11 || cap > 315) { setError("총급여는 11~315 사이로 입력해주세요."); return; }
    const message = `${exclude.trim() ? `${exclude.trim()} 안 쓰고, ` : ""}${include.trim() ? `${include.trim()} 쓰는 ` : ""}`
      + `${team.trim() || "팀컬러 추천"} ${budget}억 ${formation}, 총급여 ${salary} 이하, `
      + `${styleOptions.find(item => item.value === style)?.label} 위주 ${allEleven ? "전원 11강" : "8~11강"} 스쿼드 짜줘`
      + (trait ? `, 공격진 ${trait}` : "");
    await update("/scout-coach", { message, option_update: true, share_question: false });
  }

  const alreadySaved = saved.some(item => item.id === document?.id);
  return <section className={styles.studio} aria-label="스쿼드 추천 작업실">
    <header className={styles.header}>
      <div><span className={styles.eyebrow}>SQUAD STUDIO</span><h2>스쿼드 추천</h2>
        <p>{document ? "추천받은 조합을 내 팀으로 다듬어보세요." : "원하는 조건으로 선발 11명을 구성하세요."}</p></div>
      <div className={styles.headerActions}>
        <button type="button" className={styles.back} onClick={onBack}>← 대화로 돌아가기</button>
        {document && <button type="button" className={styles.new} onClick={onNew} disabled={locked}>＋ 새 스쿼드</button>}
      </div>
    </header>

    {saved.length > 0 && <details className={styles.library} open={!document}>
      <summary>내 스쿼드 <span>{saved.length}</span><small>이 브라우저에 저장됨</small></summary>
      <div className={styles.savedGrid}>{saved.map(item => <article key={item.id} className={styles.savedCard} data-current={item.id === document?.id}>
        <button type="button" className={styles.loadCard} disabled={locked} aria-label={`${item.name} 불러오기`}
          aria-pressed={item.id === document?.id} onClick={() => onChange({ ...item, conversation: undefined })}>
          <div className={styles.savedTitle}><b>{item.name}</b><span>{item.squad.formation}</span></div>
          <div className={styles.savedFaces}>{item.squad.rows.flat().filter((card): card is SquadPlayer => Boolean(card.sp_id)).slice(0, 4).map(card =>
            <PlayerPortrait key={card.position} player={{ sp_id: card.sp_id, face_img: "", action_img: "", fallback_img: "" }} alt={card.name} className={styles.savedFace} />)}
            <span>{item.squad.rows.flat().filter(card => card.sp_id).length}명</span></div>
          <div className={styles.savedMeta}><strong>{priceText(item.squad.total_bp)}</strong><small>급여 {item.squad.total_salary} · {savedTime.format(new Date(item.savedAt))}</small></div>
        </button>
        {deleteId === item.id ? <div className={styles.deleteConfirm}><span>저장 목록에서 삭제할까요?</span>
          <button type="button" onClick={() => remove(item.id)} disabled={locked}>삭제</button><button type="button" onClick={() => setDeleteId("")}>취소</button></div>
          : <button type="button" className={styles.delete} aria-label={`${item.name} 저장 삭제`} disabled={locked} onClick={() => setDeleteId(item.id)}>삭제</button>}
      </article>)}</div>
    </details>}

    {(error || warning || storageError) && <p className={styles.error} role="alert">{error || warning || storageError}
      {document && !document.conversation && !locked && <button type="button" onClick={() => void restore(document)}>편집 연결 다시 시도</button>}</p>}
    {notice && <p className={styles.notice} role="status">✓ {notice}</p>}
    {busy && <div className={styles.progress} role="status"><span />{document ? "선수 구성을 유지하며 시세와 조건을 확인하고 있어요." : "팀컬러·예산·급여에 맞춰 선발 11명을 구성하고 있어요."}</div>}

    {document ? <>
      <div className={styles.documentToolbar}>
        <div className={styles.nameField}><label htmlFor="squad-save-name">스쿼드 이름</label>
          <input id="squad-save-name" value={name} maxLength={60} onChange={event => setName(event.target.value)} placeholder="예: 크로스 레알 40억" disabled={locked} /></div>
        <div className={styles.documentActions}>
          <button type="button" className={styles.save} disabled={locked || !name.trim() || !loaded} onClick={() => save()}>{alreadySaved ? "변경사항 저장" : "내 스쿼드에 저장"}</button>
          {alreadySaved && <button type="button" className={styles.subtle} disabled={locked || !name.trim()} onClick={() => save(true)}>복사 저장</button>}
          <button type="button" className={styles.subtle} disabled={locked} onClick={() => void restore(document)}>시세 갱신</button>
        </div>
      </div>
      {(Number(document.squad.total_bp) > Number(document.squad.budget) || document.squad.total_salary > document.squad.salary_cap)
        && <p className={styles.error}>현재 시세 또는 급여가 설정한 한도를 넘었어요. 선수 구성은 그대로 유지했으니 원하는 자리를 조정해주세요.</p>}
      <ScoutSquadPitch squad={document.squad} busy={locked || !document.conversation} conversation={document.conversation}
        onEdit={edit} onPin={(position, pinned) => change(`${position} 고정${pinned ? " 해제" : ""}`)}
        onGrade={strict => change(strict ? "전원 11강" : "8~11강 허용")} />
      <p className={styles.footnote}>선수 구성과 조건을 이 브라우저에 보관해요. 다른 기기에는 연결되지 않으며 사이트 데이터를 삭제하면 사라져요.</p>
    </> : <div className={styles.createGrid}>
      <form className={styles.createForm} onSubmit={event => { event.preventDefault(); void recommend(); }}>
        <div className={styles.formTitle}><span>01 / 나의 조건</span><h3>어떤 팀을 만들까요?</h3><p>공격진과 센터백의 2신특을 우선으로 구성해요.</p></div>
        <div className={styles.formRow}><label>팀컬러<input value={team} onChange={event => setTeam(event.target.value)} list="squad-team-colors" maxLength={60} disabled={locked} placeholder="팀 이름 · 비워두면 추천" />
          <datalist id="squad-team-colors">{colors.map(color => <option key={color.id} value={color.name} />)}</datalist></label>
          <label>포메이션<select value={formation} onChange={event => setFormation(event.target.value)} disabled={locked}>{formations.map(value => <option key={value}>{value}</option>)}</select></label></div>
        <div className={styles.formRow}><label>전체 예산<div className={styles.unitInput}><input inputMode="decimal" value={budget} onChange={event => setBudget(event.target.value)} aria-label="전체 예산 억 BP" disabled={locked} /><span>억 BP</span></div></label>
          <label>총급여<input type="number" min={11} max={315} value={salary} onChange={event => setSalary(event.target.value)} disabled={locked} /></label></div>
        <label>플레이스타일<select value={style} onChange={event => setStyle(event.target.value)} disabled={locked}>{styleOptions.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label>
        <div className={styles.formRow}><label>꼭 넣을 선수 <small>선택</small><input value={include} onChange={event => setInclude(event.target.value)} maxLength={140} placeholder="카카, 벨링엄" disabled={locked} /></label>
          <label>제외할 선수 <small>선택</small><input value={exclude} onChange={event => setExclude(event.target.value)} maxLength={140} placeholder="호날두" disabled={locked} /></label></div>
        <div className={styles.formRow}><label>강화 범위<select value={allEleven ? "11" : "mixed"} onChange={event => setAllEleven(event.target.value === "11")} disabled={locked}><option value="mixed">8~11강 유연하게</option><option value="11">전원 11강</option></select></label>
          <label>공격진 특성<select value={trait} onChange={event => setTrait(event.target.value)} disabled={locked}><option value="">플레이스타일에 맞게</option><option>두심스스</option><option>라브트릭</option></select></label></div>
        <button type="submit" className={styles.recommend} disabled={locked}>{busy ? "스쿼드 구성 중…" : "선발 11명 추천받기"}<span aria-hidden="true">↗</span></button>
        <p className={styles.formHint}>원하는 조건이 더 있다면 <button type="button" onClick={onBack}>COACH톡에서 직접 요청</button>할 수도 있어요.</p>
      </form>
      <EmptyPitch formation={formation} />
    </div>}
    {!document && !saved.length && loaded && <div className={styles.emptyLibrary}><span aria-hidden="true">▱</span><div><strong>마음에 드는 스쿼드를 모아두세요.</strong><p>추천받은 뒤 이름을 붙여 저장하면 여기서 다시 꺼낼 수 있어요.</p></div></div>}
  </section>;
}
