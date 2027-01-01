"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ScoutCoachChat, type CoachingPrompt } from "./ScoutCoachChat";
import { SquadWorkspace } from "./SquadWorkspace";
import { readSquadDraft, writeSquadDraft, type SquadDocument } from "../../lib/squadStorage";
import { revealSection } from "../../lib/revealSection";

export function CoachWorkspace({ active, entry, entryView, feedId, selection, analysis, prompt, contextLabel }: {
  active: boolean; entry: number; feedId?: string; selection?: { context: string }; analysis?: string;
  prompt?: CoachingPrompt; contextLabel?: string; entryView: "chat" | "squad";
}) {
  const [view, setView] = useState<"chat" | "squad">("chat");
  const [document, setDocument] = useState<SquadDocument>();
  const [conversation, setConversation] = useState<string | null>();
  const [chatBusy, setChatBusy] = useState(false);
  const [squadBusy, setSquadBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [storageError, setStorageError] = useState("");
  const navigation = useRef<HTMLElement>(null);

  useEffect(() => {
    setView(entry === 0 && new URLSearchParams(window.location.search).get("view") === "squad" ? "squad" : entryView);
  }, [entry, entryView]);
  useEffect(() => {
    if (!active || window.location.pathname !== "/coach") return;
    const url = new URL(window.location.href);
    if (view === "squad") url.searchParams.set("view", "squad");
    else url.searchParams.delete("view");
    window.history.replaceState(window.history.state, "", url.pathname + url.search);
  }, [view, active]);
  useEffect(() => {
    if (active && view === "squad") return revealSection(navigation.current, "start", false);
  }, [active, view]);
  useEffect(() => {
    try { setDocument(current => current ?? readSquadDraft(window.localStorage)); }
    catch { setStorageError("이 브라우저에서 저장 공간에 접근하지 못했어요."); }
    setLoaded(true);
  }, []);
  useEffect(() => {
    if (!loaded) return;
    try { writeSquadDraft(window.localStorage, document); setStorageError(""); }
    catch { setStorageError("작업 중인 스쿼드를 브라우저에 보관하지 못했어요."); }
  }, [document, loaded]);

  const updateDocument = useCallback((next: SquadDocument) => {
    setDocument(next);
    setConversation(next.conversation ?? null);
  }, []);
  const openSquad = useCallback((next: SquadDocument) => {
    if (document?.id === next.id) setConversation(document.conversation ?? null);
    else updateDocument(next);
    setView("squad");
  }, [document, updateDocument]);

  return <>
    <nav ref={navigation} className="analysis-section-nav scout-coach-nav" aria-label="COACH톡 메뉴">
      <button type="button" aria-pressed={view === "chat"} onClick={() => setView("chat")}>질문하기</button>
      <button type="button" aria-pressed={view === "squad"} onClick={() => setView("squad")}>스쿼드 추천</button>
    </nav>
    <div hidden={view !== "chat"}>
      {contextLabel && <p className="coach-match-context">{contextLabel}</p>}
      {document && conversation === document.conversation && <p className="coach-match-context">{document.squad.team} {document.squad.formation} 스쿼드 연결됨
        <button type="button" className="btn secondary" onClick={() => openSquad(document)}>스쿼드 열기</button></p>}
      <ScoutCoachChat feedId={feedId} selection={selection} analysis={analysis} prompt={prompt}
        active={active && view === "chat"} entry={entry} onSquadReady={openSquad}
        sharedConversation={conversation} onConversationChange={setConversation}
        externalBusy={squadBusy} onBusyChange={setChatBusy} />
    </div>
    <div hidden={view !== "squad"}>
      <SquadWorkspace active={active && view === "squad"} document={document} onChange={updateDocument}
        onNew={() => { setDocument(undefined); setConversation(null); }} onBack={() => setView("chat")}
        externalBusy={chatBusy} onBusyChange={setSquadBusy} storageError={storageError} />
    </div>
  </>;
}
