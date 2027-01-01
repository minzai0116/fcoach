const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');

function checkout(cart, disabled = false) {
  const modules = new Map(), state = [], submitted = [];
  let cursor = 0;
  const jsx = (type, props) => typeof type === 'function' ? type(props) : {type, props};
  const hooks = {useState(initial) {
    const index = cursor++;
    if (!(index in state)) state[index] = initial;
    return [state[index], update => { state[index] = typeof update === 'function' ? update(state[index]) : update; }];
  }};
  function load(target) {
    if (target.endsWith('.css')) return {default: {}};
    const file = [target, target + '.tsx', target + '.ts'].find(name => fs.existsSync(name));
    if (modules.has(file)) return modules.get(file).exports;
    const module = {exports: {}};
    modules.set(file, module);
    const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), {compilerOptions: {
      module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
    }}).outputText;
    vm.runInNewContext(code, {module, exports: module.exports, require: name => name === 'react' ? hooks :
      name === 'react/jsx-runtime' ? {jsx, jsxs: jsx, Fragment: 'fragment'} : load(path.resolve(path.dirname(file), name))});
    return module.exports;
  }
  const {ShopCartComparison} = load(path.resolve(__dirname, '../components/coaching/ShopCheckout'));
  return {submitted, render() {
    cursor = 0;
    return ShopCartComparison({data: {cart}, disabled, onCartSubmit: question => submitted.push(question)});
  }};
}
function nodes(tree) {
  if (Array.isArray(tree)) return tree.flatMap(nodes);
  return tree && typeof tree === 'object' ? [tree, ...nodes(tree.props?.children)] : [];
}
const button = (tree, label) => nodes(tree).find(node => node.type === 'button' && node.props.children === label);
const item = {code: 'pack', name: '패키지', price: 1000, currency: 'FC', limit: 3, coins: 1};
const cart = (items, products = [item]) => ({plan: null, active: true, progress: 0, products, items});

test('판매 종료 상품을 빼도 정상 상품의 수량과 재계산 질문은 유지한다', () => {
  const view = checkout(cart({pack: 2, expired: 1}));
  let tree = view.render();
  assert.equal(button(tree, '최소 초기 충전액 계산').props.disabled, true);
  nodes(tree).find(node => node.type === 'button' && String(node.props.children).includes('판매 종료')).props.onClick();
  tree = view.render();
  assert.equal(nodes(tree).find(node => node.type === 'input').props.value, 2);
  assert.equal(button(tree, '최소 초기 충전액 계산').props.disabled, false);
  button(tree, '최소 초기 충전액 계산').props.onClick();
  assert.deepEqual(view.submitted, ['쓸돌 장바구니 상품코드 pack 2개']);
});

test('계정 구매 한도를 넘으면 계산을 막고 수량을 줄이면 다시 계산할 수 있다', () => {
  const view = checkout(cart({pack: 2}, [{...item, limit: 1}]));
  let tree = view.render();
  assert.equal(button(tree, '최소 초기 충전액 계산').props.disabled, true);
  nodes(tree).find(node => node.type === 'input').props.onChange({target: {valueAsNumber: 1}});
  tree = view.render();
  assert.equal(button(tree, '최소 초기 충전액 계산').props.disabled, false);
  button(tree, '최소 초기 충전액 계산').props.onClick();
  assert.deepEqual(view.submitted, ['쓸돌 장바구니 상품코드 pack 1개']);
});

test('상품 삭제 후 빈 장바구니에서는 계산을 요청하지 않는다', () => {
  const view = checkout(cart({pack: 1}));
  button(view.render(), '삭제').props.onClick();
  assert.equal(button(view.render(), '최소 초기 충전액 계산').props.disabled, true);
  assert.deepEqual(view.submitted, []);
});

test('답변 갱신 중에는 장바구니 입력과 계산 버튼을 잠근다', () => {
  const view = checkout(cart({pack: 1}), true);
  const tree = view.render();
  for (const node of nodes(tree).filter(node => ['button', 'select', 'input'].includes(node.type))) {
    assert.equal(node.props.disabled, true);
  }
  assert.deepEqual(view.submitted, []);
});
