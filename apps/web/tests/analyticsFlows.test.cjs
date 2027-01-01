const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { test } = require("node:test");
const { runInNewContext } = require("node:vm");
const ts = require("typescript");
const element = (type, props) => ({ type, props });
const tick = () => new Promise(resolve => setImmediate(resolve));

function component(file, name, props, requestApi) {
  let cursor = 0, tree;
  const state = [], effects = [], scheduled = [], events = [];
  const hooks = {
    useState(initial) {
      const index = cursor++;
      if (!(index in state)) state[index] = typeof initial === "function" ? initial() : initial;
      return [state[index], value => { state[index] = typeof value === "function" ? value(state[index]) : value; }];
    },
    useRef(initial) { const index = cursor++; return state[index] ??= { current: initial }; },
    useEffect(effect, deps) {
      const index = cursor++, previous = effects[index];
      if (!previous || deps.some((value, i) => value !== previous.deps[i])) {
        scheduled.push(() => { previous?.cleanup?.(); effects[index] = { deps, cleanup: effect() }; });
      }
    },
  };
  const module = { exports: {} };
  runInNewContext(ts.transpileModule(readFileSync(`${__dirname}/../components/coaching/${file}.tsx`, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  }).outputText, { exports: module.exports, setTimeout: setImmediate, clearTimeout: clearImmediate, require: path => {
    if (path === "react") return hooks;
    if (path === "react/jsx-runtime") return { jsx: element, jsxs: element, Fragment: "fragment" };
    if (path.endsWith("apiClient")) return { requestApi };
    if (path.endsWith("analytics")) return { trackEvent: (name, payload) => events.push({ name, ...payload }), analyticsError: error => ({ error_kind: error.code ?? "unknown" }) };
    if (path.endsWith("squadFeed")) return { feedNicknameKey: value => value.trim().toLowerCase() };
    if (path.endsWith("uiConstants")) return { MATCH_LABELS: { 60: "공식 경기" }, MATCH_TYPE_OPTIONS: [60] };
    return {};
  } });
  function render() {
    cursor = 0; tree = module.exports[name](props);
    scheduled.splice(0).forEach(run => run());
    return tree;
  }
  function find(predicate, node) {
    if (arguments.length === 1) node = tree;
    if (Array.isArray(node)) return node.map(child => find(predicate, child)).find(Boolean);
    if (!node?.props) return null;
    return predicate(node) ? node : node.props.children === undefined ? null : find(predicate, node.props.children);
  }
  render();
  return { render, find, events, unmount: () => effects.forEach(effect => effect?.cleanup?.()) };
}

test("공개 피드 목록·선택 완료는 각각 한 번 기록하고 분석 연결로 오인하지 않는다", async () => {
  const selected = [];
  const fixture = { author: "tester", feed_id: "feed1234", title: "saved feed", players: [] };
  const ui = component("SquadFeedSelector", "SquadFeedSelector", {
    nickname: "tester", selected: null, disabled: false, onChange: value => selected.push(value), onSelectingChange() {},
  }, async path => path.includes("?") ? { items: [fixture], page: 1, has_more: false } : fixture);
  await tick(); ui.render();
  ui.find(n => n.type === "button" && n.props.className === "feed-option").props.onClick();
  await tick();
  assert.deepEqual(ui.events.map(e => e.name), ["squad_feed_list_with_results", "squad_feed_list_completed", "squad_feed_selection_completed"]);
  assert.equal(selected.at(-1), fixture);
});

test("작성자 불일치와 실패한 조회는 선택 성공으로 기록하지 않는다", async () => {
  const fixture = { author: "other", feed_id: "feed1234", title: "saved feed", players: [] };
  const ui = component("SquadFeedSelector", "SquadFeedSelector", {
    nickname: "tester", selected: null, disabled: false, onChange() {}, onSelectingChange() {},
  }, async path => path.includes("?") ? { items: [fixture], page: 1, has_more: false } : fixture);
  await tick(); ui.render();
  ui.find(n => n.type === "button" && n.props.className === "feed-option").props.onClick();
  await tick();
  assert.equal(ui.events.at(-1).name, "squad_feed_selection_failed");
  assert.equal(ui.events.at(-1).properties.error_kind, "author_mismatch");
  assert.ok(!ui.events.some(e => e.name === "squad_feed_selection_completed"));
});

test("빈 공개 피드 목록은 미선택과 구분하고 공유 안내를 제공한다", async () => {
  const ui = component("SquadFeedSelector", "SquadFeedSelector", {
    nickname: "tester", selected: null, disabled: false, onChange() {}, onSelectingChange() {},
  }, async () => ({ items: [], page: 1, has_more: false }));
  await tick(); ui.render();
  assert.ok(ui.events.some(e => e.name === "squad_feed_list_empty"));
  assert.equal(ui.events.find(e => e.name === "squad_feed_list_completed").properties.result_count, 0);
  assert.ok(ui.find(n => n.type === "a" && n.props.href.includes("SquadMaker")));
  assert.ok(!ui.events.some(e => e.name === "squad_feed_selection_completed"));
});

test("다른 피드 조회가 실패해도 이전 선택을 지우지 않는다", async () => {
  const changes = [], previous = { feed_id: "previous", title: "previous", players: [] };
  const fixture = { feed_id: "feed1234", author: "tester", title: "new feed" };
  const ui = component("SquadFeedSelector", "SquadFeedSelector", {
    nickname: "tester", selected: previous, disabled: false, onChange: value => changes.push(value), onSelectingChange() {},
  }, async path => {
    if (path.includes("?")) return { items: [previous, fixture], page: 1, has_more: false };
    throw Object.assign(new Error("unavailable"), { code: "network" });
  });
  await tick(); ui.render();
  ui.find(n => n.type === "button" && n.props.className === "feed-option" && !n.props.disabled).props.onClick();
  await tick(); ui.render();
  assert.equal(changes.length, 0);
  assert.equal(ui.events.at(-1).name, "squad_feed_selection_failed");
});

test("검색한 구단의 공개 피드는 처음 세 개만 표시하고 다음 피드는 받은 목록에서 펼친다", async () => {
  let requests = 0;
  const items = Array.from({ length: 5 }, (_, i) => ({ feed_id: `feed123${i}`, author: "tester", title: `피드 ${i + 1}` }));
  const ui = component("SquadFeedSelector", "SquadFeedSelector", {
    nickname: "tester", selected: null, disabled: false, onChange() {}, onSelectingChange() {},
  }, async () => { requests += 1; return { items, page: 1, has_more: false }; });
  await tick(); ui.render();
  const options = () => ui.find(n => n.props.className === "feed-options").props.children;
  assert.equal(options().length, 3);
  ui.find(n => n.type === "button" && n.props.children === "피드 더 보기").props.onClick();
  ui.render();
  assert.equal(options().length, 5);
  assert.equal(requests, 1);
});
