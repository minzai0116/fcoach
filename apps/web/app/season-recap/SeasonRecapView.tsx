"use client";

import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import { FCoachLogo } from "../../components/FCoachLogo";
import { requestApi } from "../../lib/apiClient";
import { drawRecapSlide, loadRecapArt, recapFollowLabels, recapSlides, recapLabel, type Recap, type RecapArt } from "../../lib/seasonRecapImage";
import { SCREEN_PATHS, type ANALYSIS_SCREENS } from "../../lib/uiConstants";
import styles from "./SeasonRecap.module.css";

type Job = { status: "collecting" | "ready" | "failed"; collected: number; stage?: "queued" | "collecting" | "summarizing"; nickname?: string; reports?: Recap[]; message?: string };

export function SeasonRecapView({ club, returnScreen }: { club: string; returnScreen: (typeof ANALYSIS_SCREENS)[number] }) {
  const [attempt, setAttempt] = useState(0);
  const [job, setJob] = useState("");
  const [progress, setProgress] = useState(0);
  const [stage, setStage] = useState<Job["stage"]>("queued");
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Job>();
  const [season, setSeason] = useState(0);
  const [index, setIndex] = useState(0);
  const [showName, setShowName] = useState(true);
  const [paused, setPaused] = useState(false);
  const [touching, setTouching] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [ended, setEnded] = useState(false);
  const [art, setArt] = useState<{ report: Recap; images: RecapArt }>();
  const canvas = useRef<HTMLCanvasElement>(null);
  const gesture = useRef<{ id: number; x: number; y: number } | undefined>(undefined);
  const swiped = useRef(false);
  const report = result?.reports?.[season];
  const slides = useMemo(() => report ? recapSlides(report) : [], [report]);
  const slide = slides[index];
  const displayName = showName ? result?.nickname ?? club : "";
  const images = art?.report === report ? art?.images : undefined;
  const artReady = images !== undefined;
  const needsArt = slide?.id === "players" || slide?.id === "combo";
  const playPaused = paused || touching || hidden || ended || (needsArt && !artReady);
  const playbackLabel = ended ? "카드 처음부터 재생" : paused ? "카드 재생" : "카드 일시정지";

  useEffect(() => {
    setPaused(window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    const visibility = () => setHidden(document.hidden);
    visibility();
    document.addEventListener("visibilitychange", visibility);
    return () => document.removeEventListener("visibilitychange", visibility);
  }, []);

  useEffect(() => {
    if (!club) return;
    let active = true;
    const start = setTimeout(async () => {
      try {
        const query = new URLSearchParams({ nickname: club });
        const data = await requestApi<{ job: string } | Job>("/season-recap?" + query, { method: "POST" });
        if (!active) return;
        if ("job" in data) setJob(data.job);
        else setResult(data);
      } catch (failure) {
        if (active) setError(failure instanceof Error ? failure.message : "결산을 시작하지 못했어요.");
      }
    }, 0);
    return () => { active = false; clearTimeout(start); };
  }, [club, attempt]);

  useEffect(() => {
    if (!job) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const check = async () => {
      try {
        const data = await requestApi<Job>("/season-recap/" + job);
        if (!active) return;
        setProgress(data.collected);
        setStage(data.stage);
        if (data.status === "collecting") {
          timer = setTimeout(check, 3000);
          return;
        }
        if (data.status === "ready") {
          setResult(data);
          const completed = data.reports?.findIndex(item => item.finished && item.matches > 0) ?? -1;
          setSeason(Math.max(completed, 0));
          setIndex(0);
          setEnded(false);
        } else {
          setError(data.message ?? "결산을 불러오지 못했어요.");
        }
      } catch (failure) {
        if (!active) return;
        setError(failure instanceof Error ? failure.message : "결산을 불러오지 못했어요.");
      }
      if (active) setJob("");
    };
    void check();
    return () => { active = false; clearTimeout(timer); };
  }, [job]);

  useEffect(() => {
    if (result || error) return;
    const started = Date.now();
    setElapsed(0);
    const timer = setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(timer);
  }, [attempt, result, error]);

  useEffect(() => {
    if (!report) return;
    let active = true;
    void loadRecapArt(report).then(images => { if (active) setArt({ report, images }); });
    return () => { active = false; };
  }, [report]);

  useEffect(() => {
    if (report && slide && canvas.current) {
      drawRecapSlide(canvas.current, slide, report, displayName, index, slides.length, images ?? new Map());
    }
  }, [report, slide, displayName, index, slides.length, images]);

  function selectSlide(target: number) {
    const next = Math.max(0, Math.min(target, slides.length - 1));
    if (next !== index) {
      setEnded(false);
      setIndex(next);
    }
  }

  function advance(by: number) {
    selectSlide(index + by);
  }

  function endSlide() {
    if (index < slides.length - 1) advance(1);
    else setEnded(true);
  }

  function togglePlayback() {
    if (ended) { selectSlide(0); setPaused(false); }
    else setPaused(value => !value);
  }

  function startGesture(event: PointerEvent<HTMLDivElement>) {
    if (!event.isPrimary) return;
    swiped.current = false;
    if (event.pointerType === "mouse") return;
    gesture.current = { id: event.pointerId, x: event.clientX, y: event.clientY };
    setTouching(true);
  }

  function endGesture(event: PointerEvent<HTMLDivElement>) {
    const start = gesture.current;
    if (start?.id !== event.pointerId) return;
    gesture.current = undefined;
    setTouching(false);
    if (event.type === "pointercancel") return;
    const x = event.clientX - start.x;
    const y = event.clientY - start.y;
    if (Math.abs(x) >= 42 && Math.abs(x) > Math.abs(y) * 1.2) {
      swiped.current = true;
      advance(x < 0 ? 1 : -1);
    }
  }

  function saveImage() {
    if (!slide || !report) return;
    setPaused(true);
    const ready = document.createElement("canvas");
    drawRecapSlide(ready, slide, report, displayName, index, slides.length, images ?? new Map(), true);
    const anchor = document.createElement("a");
    anchor.href = ready.toDataURL("image/png");
    anchor.download = "fcoach-" + (report.period?.end ?? report.season) + "-" + String(index + 1).padStart(2, "0") + "-" + slide.id + ".png";
    anchor.click();
  }

  if (!club) return <main className={styles.page}><div className={styles.shell}>
    <FCoachLogo onNavigate={() => window.location.assign("/search")} />
    <section className={styles.waiting}>
      <h1>월말 결산</h1><p>구단을 조회하고 경기 분석 화면에서 월말 결산을 열어보세요.</p>
      <a className={styles.primary} href="/search">경기 검색으로 이동</a>
    </section>
  </div></main>;

  const returnPath = SCREEN_PATHS[returnScreen];
  const returnUrl = returnPath + "?" + new URLSearchParams({ club, recap: "analysis" });
  return <main className={styles.page}>
    <div className={styles.shell}>
      <header className={styles.top}>
        <FCoachLogo onNavigate={() => window.location.assign("/search")} />
        <a className={styles.back} href={returnUrl} onClick={event => {
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || !document.referrer) return;
          const previous = new URL(document.referrer);
          if (previous.origin === window.location.origin && previous.pathname === returnPath && previous.searchParams.get("club") === club) {
            event.preventDefault();
            window.history.back();
          }
        }}><span aria-hidden="true">‹</span> 경기 분석으로</a>
      </header>
      {error && <section className={styles.waiting}>
        <h1>월말 결산</h1><p role="alert">{error}</p>
        <button type="button" className={styles.primary} onClick={() => { setError(""); setProgress(0); setStage("queued"); setAttempt(value => value + 1); }}>다시 시도</button>
      </section>}
      {!error && !report && <section className={styles.waiting} aria-live="polite">
        <h1>{club} 월말 결산</h1>
        <p className={styles.status}><span aria-hidden="true" />{stage === "summarizing" ? "선수와 경기 기록 정리 중" : stage === "collecting" ? "공식경기 기록 수집 중" : "결산 수집 요청 중"}</p>
        <div className={styles.collection}>
          <div><strong>{progress > 0 ? progress.toLocaleString("ko-KR") + "경기 확인" : "최근 30일의 기록을 확인하고 있어요"}</strong><span role="timer" aria-live="off">{elapsed}초 경과</span></div>
          <div className={styles.collectionBar} aria-hidden="true"><i /></div>
          <p>처음 조회하는 구단은 경기 수에 따라 시간이 걸릴 수 있어요.</p>
        </div>
      </section>}
      {report?.partial_coverage && <p role="status">조회 가능한 경기 기록 일부가 빠졌을 수 있어요.</p>}
      {report && slide && <section className={styles.deck} aria-label="월말 결산 결과">
        {(result?.reports?.length ?? 0) > 1 && <label className={styles.seasonSelect}>월
          <select value={season} onChange={event => { setSeason(Number(event.target.value)); setEnded(false); setIndex(0); }}>
            {result?.reports?.map((item, i) => <option key={item.season} value={i}>{recapLabel(item)}</option>)}
          </select>
        </label>}
        <nav className={styles.tabs} aria-label="결산 부문">
          {slides.map((item, i) => <button type="button" key={item.id} aria-current={index === i ? "step" : undefined}
            onClick={() => selectSlide(i)}>{item.name}</button>)}
        </nav>
        <div className={styles.frame}>
          <button type="button" className={styles.arrow} data-direction="previous" aria-label="이전 카드"
            disabled={!index} onClick={() => advance(-1)}><span aria-hidden="true" /></button>
          <div className={styles.card} role="group" aria-label={slide.name}
            onPointerDown={startGesture} onPointerUp={endGesture} onPointerCancel={endGesture}
            onClickCapture={event => {
              if (!swiped.current || !event.detail) return;
              swiped.current = false;
              event.preventDefault();
              event.stopPropagation();
            }}>
            <canvas ref={canvas} role="img" aria-label={[recapLabel(report), slide.name, ...slide.title, slide.value, slide.note, slide.accessibility, ...slide.rows.flat()].filter(Boolean).join(" · ")} />
            <div key={report.season + ":" + index} className={styles.progress} data-paused={playPaused} aria-hidden="true"
              style={{ color: slide.accent }}>
              {slides.map((item, i) => <span key={item.id} data-step={i < index ? "done" : i === index ? "current" : "next"}>
                <i onAnimationEnd={i === index ? endSlide : undefined} />
              </span>)}
            </div>
            <button type="button" className={styles.tapZone} data-direction="previous" aria-label="왼쪽 영역: 이전 카드"
              aria-disabled={!index} onClick={() => advance(-1)} />
            <button type="button" className={styles.playback} aria-label={playbackLabel} title={playbackLabel} onClick={togglePlayback}
              onKeyDown={event => {
                if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
                  event.preventDefault();
                  advance(event.key === "ArrowLeft" ? -1 : 1);
                }
              }}>
            </button>
            <button type="button" className={styles.tapZone} data-direction="next" aria-label="오른쪽 영역: 다음 카드"
              aria-disabled={index === slides.length - 1} onClick={() => advance(1)} />
            {(paused || ended) && <span className={styles.playIcon} aria-hidden="true">▶</span>}
            {slide.focus && <a className={styles.follow} style={{ color: slide.accent }} href={(slide.focus === "goals" ? "/diagnosis" : "/players") + "?" +
              new URLSearchParams({ club, recap: slide.focus })}>
              <span>{recapFollowLabels[slide.focus]}</span><b aria-hidden="true">→</b>
            </a>}
          </div>
          <button type="button" className={styles.arrow} data-direction="next" aria-label="다음 카드"
            disabled={index === slides.length - 1} onClick={() => advance(1)}><span aria-hidden="true" /></button>
        </div>
        <div className={styles.save}>
          <label className={styles.check}><input type="checkbox" checked={showName} onChange={event => setShowName(event.target.checked)} />구단주명 표시</label>
          <button className={styles.primary} type="button" onClick={saveImage}
            disabled={needsArt && !artReady}>카드 이미지 저장</button>
        </div>
      </section>}
    </div>
  </main>;
}
