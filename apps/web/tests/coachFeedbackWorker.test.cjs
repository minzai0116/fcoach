const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { runInNewContext } = require('node:vm');
const { timingSafeEqual } = require('node:crypto');
const path = require('node:path');
const context = { Request, Response, URL, TextEncoder, crypto: { subtle: { timingSafeEqual } } };
runInNewContext(readFileSync(path.join(__dirname, '../../../scripts/coach_feedback_worker.mjs'), 'utf8')
  .replace('export default', 'globalThis.worker ='), context);

test('private relay preserves feedback and accepts only authenticated recap notifications', async () => {
  const key = 'a'.repeat(64), forwarded = [];
  const env = { COACH_FEEDBACK_KEY: key, COACH_FEEDBACK: { fetch: async request => {
    forwarded.push({ path: new URL(request.url).pathname, body: await request.json() });
    return new Response(null, { status: request.url.endsWith('/request') ? 202 : 204 });
  } } };
  const send = (url, authorization = 'Bearer ' + key) => context.worker.fetch(new Request('https://private.example' + url, {
    method: 'POST', headers: { Authorization: authorization }, body: JSON.stringify({ ouid: 'test-ouid', active: '2026-12' }),
  }), env);
  assert.equal((await send('/internal/season-recap/request', 'Bearer wrong')).status, 401);
  assert.equal((await send('/internal/other')).status, 404);
  assert.equal((await send('/internal/season-recap/request?url=untrusted')).status, 404);
  assert.equal(forwarded.length, 0);
  assert.equal((await send('/internal/season-recap/request')).status, 202);
  assert.equal((await send('/internal/coach-feedback')).status, 204);
  assert.deepEqual(forwarded.map(item => item.path), ['/internal/season-recap/request', '/internal/coach-feedback']);
});
