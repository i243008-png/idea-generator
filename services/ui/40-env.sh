#!/bin/sh
set -eu
API_URL="${API_BASE_URL:-http://localhost:8000}"
cat <<EOF > /usr/share/nginx/html/env.js
window.__APP_CONFIG__ = {
  API_BASE_URL: "${API_URL}"
};
EOF
