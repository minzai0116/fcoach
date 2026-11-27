#!/bin/sh
set -eu

endpoint=http://127.0.0.1:11435
for delay in 1 1 2 2 3 3 5 5 5 5; do
    if /usr/bin/curl -fs --max-time 1 "$endpoint/api/version" >/dev/null; then
        exec /usr/bin/curl -fsS --max-time 30 -o /dev/null -H 'Content-Type: application/json' \
            --data '{"model":"qwen3.5:4b","prompt":"","stream":false,"keep_alive":"10m","options":{"num_ctx":2048}}' \
            "$endpoint/api/generate"
    fi
    /bin/sleep "$delay"
done
echo 'Ollama did not become ready after login.' >&2
exit 1
