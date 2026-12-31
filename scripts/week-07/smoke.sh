#!/usr/bin/env bash
set -euo pipefail
for handler in api data; do
  id=$(docker run -d --read-only --tmpfs /tmp -p 127.0.0.1::8080 w07 "app.w07.$handler.handler")
  trap 'docker stop "$id" >/dev/null' EXIT
  endpoint=$(docker port "$id" 8080/tcp)
  body='{}'
  expected='.error == 422'
  if [[ $handler == api ]]; then
    body='{"version":"2.0","rawPath":"/health","headers":{},"requestContext":{"http":{"method":"GET","path":"/health","sourceIp":"127.0.0.1"}}}'
    expected='.statusCode == 200 and (.body|fromjson|.ok)'
  fi
  curl -fsS --retry 8 --retry-connrefused --max-time 25 -d "$body" "http://$endpoint/2015-03-31/functions/function/invocations" | jq -e "$expected"
  docker stop "$id" >/dev/null
  trap - EXIT
done
