const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");
const ts = require("typescript");

function storage() {
  const data = new Map();
  return { getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value) };
}
function client(url = "https://fcoach.fun/search", env = {}, fetchImpl) {
  const requests = [], timers = new Map(), listeners = {};
  const listen = (name, callback) => { listeners[name] = callback; };
  const document = { referrer: "https://m.inven.co.kr/board?private=hidden", visibilityState: "visible", addEventListener: listen };
  const window = { location: new URL(url), localStorage: storage(), sessionStorage: storage(), screen: { width: 390, height: 844 }, addEventListener: listen };
  const module = { exports: {} };
  runInNewContext(ts.transpileModule(readFileSync(`${__dirname}/../lib/analytics.ts`, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, {
    exports: module.exports, require: () => ({ API_BASE_URL: "https://api.fcoach.fun" }), window,
    document, TextEncoder,
    setTimeout: callback => { const id = timers.size + 1; timers.set(id, callback); return id; },
    clearTimeout: id => timers.delete(id),
    process: { env: { NODE_ENV: "production", ...env } }, crypto: { randomUUID: () => "anonymous-browser" },
    URL, Date, fetch: fetchImpl ?? ((url, init) => { requests.push({ url, body: JSON.parse(init.body) }); return Promise.resolve({ ok: true }); }),
  });
  const records = () => requests.flatMap(r => r.body.events?.map(body => ({ ...r, body })) ?? [r]);
  return { api: module.exports, window, document, requests, records, timers, listeners };
}

test("주소가 그대로인 갱신·모드 변경·StrictMode 반복은 페이지뷰를 늘리지 않는다", () => {
  const { api, window, records } = client();
  api.trackPageView(); api.trackPageView();
  api.trackEvent("change_match_type", { matchType: 52 });
  window.location = new URL("https://fcoach.fun/search?matchType=52#detail");
  api.trackPageView();
  api.flushAnalytics();
  assert.equal(records().filter(r => r.body.event_name === "page_view").length, 1);
  assert.equal(records().filter(r => r.url.includes("nexon.com")).length, 1);
  window.location = new URL("https://fcoach.fun/players"); api.trackPageView();
  window.location = new URL("https://fcoach.fun/search"); api.trackPageView();
  api.flushAnalytics();
  assert.equal(records().filter(r => r.body.event_name === "page_view").length, 3);
  assert.equal(records().filter(r => r.url.includes("nexon.com")).length, 3);
  assert.equal(records().filter(r => r.body.event_name === "visitor_first_seen").length, 1);
});

test("PC·모바일 모두 운영 호스트에서만 전송하고 개발·미리보기는 제외한다", () => {
  for (const [url, env] of [
    ["http://localhost:3010/search", {}], ["http://127.0.0.1:3010/search", {}],
    ["https://web-preview.vercel.app/search", {}], ["https://fcoach.fun/search", { NODE_ENV: "development" }],
    ["https://fcoach.fun/search", { NEXT_PUBLIC_VERCEL_ENV: "preview" }],
    ["https://fcoach.fun/search", { NEXT_PUBLIC_ANALYTICS_DISABLED: "true" }],
  ]) {
    const { api, requests } = client(url, env); api.trackPageView(); api.trackEvent("before_after_completed");
    assert.equal(requests.length, 0, `${url} ${JSON.stringify(env)}`);
    assert.equal(api.beforeSendAnalytics({ type: "pageview", url }), null);
  }
  const { api, requests } = client("https://www.fcoach.fun/tracking"); api.trackPageView();
  assert.equal(requests.filter(r => r.url.includes("nexon.com")).length, 1);
});

test("Vercel도 같은 경로 갱신을 중복 수집하지 않고 실제 되돌아가기는 기록한다", () => {
  const { api } = client();
  const send = path => api.beforeSendAnalytics({ type: "pageview", url: `https://fcoach.fun${path}` });
  assert.equal(send("/search?nickname=hidden").url, "https://fcoach.fun/search");
  assert.equal(send("/search?mode=52"), null);
  assert.ok(send("/players"));
  assert.equal(send("/habits/"), null);
  assert.ok(send("/search"));
});

test("별칭·URL·식별 정보가 수집 데이터에 섞이지 않는다", () => {
  const { api, records } = client("https://fcoach.fun/habits/?nickname=private#player");
  api.trackPageView();
  api.trackEvent("squad_feed_connection_completed", { ouid: "private-ouid", properties: { linked_records: 11 } });
  api.flushAnalytics();
  const requests = records();
  const json = JSON.stringify(requests);
  assert.ok(!json.includes("private"));
  assert.equal(requests.find(r => r.body.event_name === "page_view").body.path, "/players");
  assert.equal(requests.find(r => r.url.includes("nexon.com")).body.href, "https://fcoach.fun/players");
  assert.equal(requests.find(r => r.body.event_name === "squad_feed_connection_completed").body.properties.linked_records, 11);
});

test("수집 서버나 브라우저 저장소 장애가 실제 기능을 막지 않는다", async () => {
  const { api, window } = client(undefined, {}, () => Promise.reject(new Error("offline")));
  assert.doesNotThrow(() => api.trackPageView());
  await new Promise(resolve => setImmediate(resolve));
  window.localStorage.getItem = () => { throw new Error("storage disabled"); };
  assert.doesNotThrow(() => api.trackEvent("before_after_failed", { properties: api.analyticsError({ code: "timeout" }) }));
});

test("분석 결과의 피드 연결은 선택과 구분하며 불일치를 실제 선수 연결로 해석하지 않는다", () => {
  const { api, requests, records } = client();
  api.trackFeedConnection({ status: "available", author_status: "matched", mode_status: "matched",
    summary: { linked: 11, different: 0, withheld: 0 } }, 60);
  api.trackFeedConnection({ status: "available", author_status: "mismatch", mode_status: "matched",
    summary: { linked: 0, different: 11, withheld: 0 } }, 60);
  api.trackFeedConnection({ status: "unavailable" }, 60);
  api.flushAnalytics();
  assert.equal(requests.length, 1);
  const events = records();
  assert.equal(events.length, 3);
  assert.equal(events[0].body.event_name, "squad_feed_connection_completed");
  assert.equal(events[0].body.properties.coaching_linked, true);
  assert.equal(events[1].body.properties.coaching_linked, false);
  assert.equal(events[2].body.event_name, "squad_feed_connection_failed");
});

test("분석 오류는 허용된 원인 코드만 보내며 원문 메시지를 보내지 않는다", () => {
  const { api } = client();
  assert.equal(api.analyticsError({ code: "http", status: 400, reason: "no_matching_matches" }).reason_code, "no_matching_matches");
  const detail = api.analyticsError({ code: "http", status: 400, reason: "private nickname", message: "private message" });
  assert.ok(!JSON.stringify(detail).includes("private"));
});

test("이벤트 12개는 요청 하나로 보내고 모든 이름·조건을 유지한다", () => {
  const { api, requests, timers } = client();
  for (let i = 0; i < 12; i++) api.trackEvent("run_analysis", { properties: { index: i } });
  assert.equal(requests.length, 1);
  assert.ok(requests[0].url.endsWith("/events/batch"));
  assert.deepEqual(requests[0].body.events.map(e => e.properties.index), Array.from({length: 12}, (_, i) => i));
  assert.equal(timers.size, 0);
  api.flushAnalytics();
  assert.equal(requests.length, 1);
});

test("3초 타이머·화면 숨김·페이지 이탈은 남은 이벤트를 한 번만 전송한다", () => {
  const { api, requests, timers, listeners, document } = client();
  api.trackEvent("page_view");
  assert.equal(requests.length, 0);
  [...timers.values()][0]();
  assert.equal(requests.length, 1);
  api.trackEvent("run_analysis");
  document.visibilityState = "hidden";
  listeners.visibilitychange(); listeners.pagehide();
  assert.equal(requests.length, 2);
  api.trackEvent("before_after_completed");
  assert.equal(requests.length, 3);
});

test("한글 속성이 커도 전송 크기를 제한하고 API 롤백 때만 구형 경로를 사용한다", async () => {
  const { api, requests } = client();
  for (let i = 0; i < 10; i++) api.trackEvent("run_analysis", { properties: { text: "한".repeat(3000) } });
  api.flushAnalytics();
  assert.ok(requests.length > 1);
  assert.equal(requests.reduce((n, r) => n + r.body.events.length, 0), 10);
  for (const request of requests) assert.ok(Buffer.byteLength(JSON.stringify(request.body)) < 49_000);
  const calls = [];
  const old = client(undefined, {}, (url, init) => {
    calls.push(url); return Promise.resolve({ status: calls.length === 1 ? 404 : 200 });
  });
  old.api.trackEvent("page_view"); old.api.flushAnalytics();
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(calls[0].endsWith("/events/batch"));
  assert.ok(calls[1].endsWith("/events/track"));
});
