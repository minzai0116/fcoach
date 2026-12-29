const PATH = "/internal/coach-feedback";
const RECAP_PATH = "/internal/season-recap/request";
const MAX_BYTES = 8192;
const encoder = new TextEncoder();

const response = status => new Response(null, { status, headers: { "Cache-Control": "no-store" } });

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "POST" || ![PATH, RECAP_PATH].includes(url.pathname) || url.search) return response(404);

    const authorization = request.headers.get("Authorization") ?? "";
    const supplied = authorization.match(/^Bearer ([a-f0-9]{64})$/)?.[1];
    const key = env.COACH_FEEDBACK_KEY ?? "";
    if (!supplied || !/^[a-f0-9]{64}$/.test(key) ||
        !crypto.subtle.timingSafeEqual(encoder.encode(supplied), encoder.encode(key))) return response(401);

    if (!request.body || Number(request.headers.get("Content-Length")) > MAX_BYTES) return response(413);
    const reader = request.body.getReader();
    const body = new Uint8Array(MAX_BYTES);
    let size = 0;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      if (size + value.byteLength > MAX_BYTES) {
        await reader.cancel();
        return response(413);
      }
      body.set(value, size);
      size += value.byteLength;
    }
    try {
      const saved = await env.COACH_FEEDBACK.fetch(new Request(`http://127.0.0.1:8769${url.pathname}`, {
        method: "POST",
        headers: { Authorization: authorization, "Content-Type": "application/json" },
        body: body.subarray(0, size),
        redirect: "manual",
      }));
      return response([202, 204, 400, 413, 429].includes(saved.status) ? saved.status : 502);
    } catch {
      return response(502);
    }
  },
};
