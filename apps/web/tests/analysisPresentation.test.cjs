const assert = require('node:assert/strict');
const { readFileSync, existsSync } = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const { runInNewContext } = require('node:vm');
const ts = require('typescript');

function load(file) {
  const source = [file, file + '.ts'].find(candidate => existsSync(candidate));
  const output = { exports: {} };
  runInNewContext(ts.transpileModule(readFileSync(source, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText, { exports: output.exports, Error, process: { env: {} },
    require: name => load(path.resolve(path.dirname(source), name)) });
  return output.exports;
}

const display = load(path.resolve(__dirname, '../lib/analysisPresentation'));

test('분리한 선수 성과 표시는 선수 식별자와 강화별 기록을 유지한다', () => {
  const fixture = JSON.parse(readFileSync(path.resolve(__dirname, '../../api/tests/fixtures/player_report_contract.json'), 'utf8'));
  const players = display.reportRows(fixture.expected);
  assert.equal(players.length, 5);
  assert.equal(new Set(players.map(display.playerStableKey)).size, 5);
  assert.equal(players.filter(player => player.sp_id === 100000001).length, 2);
  const highlights = display.buildPlayerSpotlights(players);
  assert.equal(highlights.length, 4);
  assert.equal(new Set(highlights.map(item => display.playerStableKey(item.player))).size, 4);
  assert.equal(highlights[0].title, '우리 팀 MVP');
});

test('출전 기록과 선수 정보가 없으면 가짜 선수나 합작을 만들지 않는다', () => {
  assert.equal(display.reportRows({ players: [{ sp_id: 1, appearances: 0 }, { sp_id: 0, appearances: 2 }] }).length, 0);
  assert.equal(display.buildPlayerSpotlights([]).length, 0);
  assert.equal(display.normalizeChemistryPair({ players: [] }), null);
});

test('중복된 선수 기록만 남아도 하이라이트를 채우느라 반복하지 않는다', () => {
  const fixture = JSON.parse(readFileSync(path.resolve(__dirname, '../../api/tests/fixtures/player_report_contract.json'), 'utf8'));
  const player = display.reportRows(fixture.expected)[0];
  assert.equal(display.buildPlayerSpotlights([player, player, player]).length, 1);
});

test('분리한 코칭 카드는 추천 순서를 유지하고 서버 입력을 변경하지 않는다', () => {
  const input = [{ action_code: 'later', action_rank: 2, title: '나중' }, { action_code: 'first', rank: 1, title: '먼저' }];
  const cards = display.toActionCards(input);
  assert.equal(cards[0].actionCode, 'first');
  assert.equal(cards[1].rank, 2);
  assert.equal(input[0].action_code, 'later');
});

test('이전 경기 비교값은 목표 수치나 랭커 수치로 바꾸지 않는다', () => {
  const rows = [{ metric_name: 'goals_per_sot', metric_label: '유효슛당 득점', user_value: .3,
    benchmark_value: .4, gap_value: -.1, higher_is_better: true }];
  const targets = display.buildCoachTargets('LOW_FINISHING', rows, null);
  assert.equal(targets.length, 1);
  assert.equal(targets[0].currentText, '30.0%');
  assert.equal(targets[0].benchmarkText, '40.0%');
  assert.ok(targets[0].reasonText.includes('실측값'));
});

test('숫자 누락·잘못된 날짜·지원하지 않는 경기 옵션은 기존 대체 표시를 유지한다', () => {
  assert.equal(display.formatFixed(NaN), '0.00');
  assert.equal(display.formatDate('not-a-date'), 'not-a-date');
  assert.equal(display.formatDate(undefined), '-');
  assert.equal(display.normalizeMatchType('50', 60), 50);
  assert.equal(display.normalizeMatchType(999, 60), 60);
  assert.equal(display.normalizeWindowSize(999, 30), 30);
  assert.equal(display.toProgressPercent(150, 100), 100);
  assert.equal(display.toProgressPercent(1, 0), 0);
});

test('연결 오류는 내부 오류 메시지를 그대로 노출하지 않고 기존 안내를 유지한다', () => {
  assert.ok(display.normalizeErrorMessage(new Error('Failed to fetch'), '').includes('서비스 응답'));
  assert.ok(display.normalizeErrorMessage(new Error('timeout'), '').includes('응답 시간'));
  assert.equal(display.normalizeErrorMessage(null, '다시 시도해주세요'), '다시 시도해주세요');
});
