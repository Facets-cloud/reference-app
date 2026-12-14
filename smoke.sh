#!/usr/bin/env bash
# End-to-end check against a running deployment: /status all green, then upload -> processed.
#   ./smoke.sh https://<load-balancer-address>     (defaults to http://localhost:8080)
# Needs: curl, python3. Exit 0 = pass.
set -euo pipefail
BASE=${1:-${BASE_URL:-http://localhost:8080}}; BASE=${BASE%/}
STATUS_WAIT=${STATUS_WAIT:-180}; JOB_WAIT=${JOB_WAIT:-120}
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }
fail() { echo "FAIL: $*" >&2; exit 1; }

echo "1/4 waiting for $BASE/status to be all green (up to ${STATUS_WAIT}s)"
deadline=$((SECONDS + STATUS_WAIT))
until curl -fsS -m 15 "$BASE/status" -o "$TMP/status.json" 2>/dev/null; do
  if ((SECONDS > deadline)); then
    [[ -s $TMP/status.json ]] && python3 -m json.tool "$TMP/status.json" >&2
    fail "/status not green"
  fi
  sleep 5
done
json '" ".join(f"{k}=ok" for k in d["checks"])' < "$TMP/status.json"

echo "2/4 uploading a test image"
# 16x16 PNG built with the stdlib (unique per run so checksums never collide across runs)
python3 - "$TMP/smoke.png" <<'PY'
import os, struct, sys, zlib
w = h = 16; seed = os.urandom(3)
raw = b"".join(b"\x00" + seed * w for _ in range(h))
chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
open(sys.argv[1], "wb").write(png)
PY
curl -fsS -m 30 -F "file=@$TMP/smoke.png;type=image/png" "$BASE/api/uploads" -o "$TMP/job.json" || fail "upload rejected"
id=$(json 'd["id"]' < "$TMP/job.json"); want=$(python3 -c "import hashlib;print(hashlib.sha256(open('$TMP/smoke.png','rb').read()).hexdigest())")
echo "    job $id"

echo "3/4 waiting for the worker (up to ${JOB_WAIT}s)"
deadline=$((SECONDS + JOB_WAIT)); st=queued
while ((SECONDS <= deadline)); do
  curl -fsS -m 15 "$BASE/api/jobs/$id" -o "$TMP/job.json" && st=$(json 'd["status"]' < "$TMP/job.json")
  [[ $st == done || $st == failed ]] && break
  sleep 3
done
[[ $st == done ]] || fail "job status=$st: $(json 'd.get("error")' < "$TMP/job.json")"

echo "4/4 verifying results in the object store"
got=$(json 'd["checksum_sha256"]' < "$TMP/job.json"); [[ $got == "$want" ]] || fail "checksum $got != $want"
curl -fsS -m 15 "$BASE/api/jobs/$id/result" | json 'd["signature_hmac_sha256"]' >/dev/null || fail "result.json missing or unsigned"
curl -fsS -m 15 "$BASE/api/jobs/$id/thumbnail" -o "$TMP/thumb.png" || fail "thumbnail missing"
echo "PASS"
