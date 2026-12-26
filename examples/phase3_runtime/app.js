const http = require('node:http');
const crypto = require('node:crypto');

http.createServer((request, response) => {
  response.setHeader('content-type', 'application/json');
  if (request.url === '/readyz' || request.url === '/healthz') {
    response.end(JSON.stringify({ ok: true }));
    return;
  }
  const secret = process.env.PHASE3_DUMMY_SECRET;
  response.end(JSON.stringify({
    buildLabel: process.env.NEXT_PUBLIC_LABEL,
    runtimeLabel: process.env.PHASE3_RUNTIME_LABEL ?? null,
    secretPresent: secret !== undefined,
    secretSha256: secret ? crypto.createHash('sha256').update(secret).digest('hex') : null,
  }));
}).listen(Number(process.env.PORT || 8080), '0.0.0.0');
