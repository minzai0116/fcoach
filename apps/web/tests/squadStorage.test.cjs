const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

const target = path.resolve(__dirname, '../lib/squadStorage.ts');
const moduleObject = {exports: {}};
vm.runInNewContext(ts.transpileModule(fs.readFileSync(target, 'utf8'), {compilerOptions: {
  module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
}}).outputText, {module: moduleObject, exports: moduleObject.exports, crypto: {randomUUID: () => 'new-id'}});
const store = moduleObject.exports;
function memory() {
  const values = new Map();
  return {values, getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key)};
}
function document() {
  const positions = ['LS','RS','LM','RM','LDM','RDM','LB','LCB','RCB','RB','GK'];
  const players = positions.map((position, index) => ({position, sp_id: 870000001+index, grade: 8, name: '선수', season: 'TEST',
    bp: '100000000', salary: 27, ovr: 130, locked: index===0, style_stats: [], new_traits: {intrinsic: ['2개의 심장'], additional: '스피드스터'}}));
  return {id: 'saved-1', name: '레알 테스트', conversation: 'a'.repeat(32), squad: {
    formation:'4-2-2-2',team:'레알 마드리드',budget:'4000000000',total_bp:'1100000000',total_salary:297,salary_cap:315,
    min_grade:8,max_grade:11,checked_at:'2027-01-01T00:00:00Z',rows:[players.slice(0,2),players.slice(2,4),players.slice(4,6),players.slice(6,10),players.slice(10)]},
    draft:{version:1,settings:{formation:'4-2-2-2',team:'레알 마드리드',color_id:1018,budget:4000000000,salary:315,
      style:'cross',min_grade:8,max_grade:11,pins:[{name:'선수',player:1,sp_id:players[0].sp_id,grade:8}],excluded_players:[{player:20801,name:'호날두'}]},
      slots:players.map(({position,sp_id,grade,locked})=>({position,sp_id,grade,locked}))}};
}

test('저장 후 다시 읽어도 선수·강화·고정·제외 조건을 유지하며 임시 대화 ID는 보관하지 않는다',()=>{
  const storage=memory(), original={...document(),savedAt:'2027-01-01T01:00:00Z'};
  store.writeSavedSquads(storage,[original]);
  const result=store.readSavedSquads(storage);
  assert.equal(result.items.length,1);assert.equal(result.warning,'');
  assert.equal(result.items[0].conversation,undefined);
  assert.deepEqual(JSON.parse(JSON.stringify(result.items[0].draft)),original.draft);
  assert.deepEqual(JSON.parse(JSON.stringify(result.items[0].squad)),original.squad);
});
test('잘못된 특성 로고 자료는 화면을 중단시키지 않고 저장 검증에서 걸러낸다',()=>{
  const value=document(); value.squad.rows[0][0].new_traits.icons='invalid';
  assert.equal(store.validSquadDocument(value),false);
});
test('작업 중 스쿼드도 새로고침 후 복원하며 새 작업을 시작하면 임시본만 지운다',()=>{
  const storage=memory(), value=document();
  store.writeSavedSquads(storage,[{...value,savedAt:'2027-01-01T01:00:00Z'}]);
  store.writeSquadDraft(storage,value);
  assert.equal(store.readSquadDraft(storage).conversation,undefined);
  store.writeSquadDraft(storage);
  assert.equal(store.readSquadDraft(storage),undefined);
  assert.equal(store.readSavedSquads(storage).items.length,1);
});
test('손상된 저장 자료를 읽을 때 기존 내용을 덮어쓰지 않는다',()=>{
  const storage=memory();storage.setItem('fcoach:saved-squads:v1','{broken');
  const result=store.readSavedSquads(storage);
  assert.equal(result.items.length,0);assert.ok(result.warning);
  assert.equal(storage.getItem('fcoach:saved-squads:v1'),'{broken');
});
test('정상 스쿼드는 살리고 잘못된 자리·버전·가격 형식은 제외한다',()=>{
  const good={...document(),savedAt:'2027-01-01T01:00:00Z'};
  for(const corrupt of [item=>item.draft.version=2,item=>item.draft.slots.pop(),item=>item.squad.rows[0][0].bp='invalid',
    item=>item.squad.rows[0][1].position='LS',item=>item.squad.rows[0][0].grade=13]){
    const storage=memory(), bad=structuredClone(good);bad.id='bad';corrupt(bad);
    storage.setItem('fcoach:saved-squads:v1',JSON.stringify({version:1,items:[good,bad]}));
    const result=store.readSavedSquads(storage);assert.equal(result.items.length,1);assert.equal(result.items[0].id,good.id);assert.ok(result.warning);
  }
});
test('저장 공간 오류를 성공으로 표시하지 않는다',()=>{
  assert.throws(()=>store.writeSavedSquads({setItem:()=>{throw new Error('quota');}},[{...document(),savedAt:'2027-01-01T01:00:00Z'}]),/저장하지 못/);
});
test('빈 자리가 있어도 저장·복원할 수 있다',()=>{
  const storage=memory(), value=document();
  value.squad.rows[4][0]={position:'GK'};value.draft.slots[10]={position:'GK'};
  store.writeSquadDraft(storage,value);assert.ok(store.readSquadDraft(storage));
});
test('서버 스쿼드 결과에서 편집 가능한 작업본을 만들고 부분 추천은 만들지 않는다',()=>{
  const value=document();
  const next=store.documentFromReply({squad:value.squad,squad_draft:value.draft,conversation:value.conversation},'스쿼드 짜줘');
  assert.equal(next.id,'new-id');assert.equal(next.conversation,value.conversation);assert.equal(next.question,'스쿼드 짜줘');
  assert.equal(store.documentFromReply({attack:{lineups:[]}}),undefined);
});
