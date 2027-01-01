const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const moduleObject = {exports: {}};
vm.runInNewContext(ts.transpileModule(fs.readFileSync(path.resolve(__dirname, '../lib/squadPresentation.ts'), 'utf8'),
  {compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022}}).outputText,
  {module: moduleObject, exports: moduleObject.exports});
const view = moduleObject.exports;

test('포메이션은 포지션별 핵심 능력치와 고유·추가 특성을 구분한다', () => {
  const card = {position: 'LS', attributes: {'속력': 150, '골 결정력': 148, '위치 선정': 147},
    style_stats: [{label: '속력', value: 99}], new_traits: {intrinsic: ['스피드스터'], additional: '트릭스터',
      icons: [{code: 65, label: '트릭스터', source: 'additional', icon_url: 'https://example.test/trait_icon_65.png'}]}};
  assert.equal(view.squadCoreStats(card)[0].value, 150);
  assert.equal(view.squadTraits(card)[0].source, '고유');
  assert.equal(view.squadTraits(card)[1].icon, 'https://example.test/trait_icon_65.png');
  assert.equal(view.squadTraits(card)[1].short, undefined);
  assert.equal(view.squadTraits(card)[1].source, '장착 추천');
  card.position = 'LCB'; card.attributes = {'태클': 142, '몸싸움': 143};
  assert.equal(view.squadCoreStats(card).find(stat => stat.label === '태클').value, 142);
});
test('구형 저장본도 확인된 능력치만 표시하고 수치를 만들지 않는다', () => {
  assert.equal(view.squadCoreStats({position: 'GK', style_stats: []}).length, 0);
  assert.equal(view.squadCoreStats({position: 'RM', style_stats: [{label: '드리블', value: 145}]}).length, 1);
  assert.equal(view.squadCardCost('8700000000'), '87억');
});
