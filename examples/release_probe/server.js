const http = require("node:http");
const mode = process.env.PROBE_MODE || "v1";
if (mode === "crash") process.exit(1);
// Only run the memory fixture with a 96 MiB container limit.
if (mode === "memory") global.allocation = Buffer.alloc(160 * 1024 * 1024, 1);
const server = http.createServer((request, response) => {
  if (request.url === "/readyz" && Date.now() > Number(process.env.EXPIRES_MS)) response.statusCode = 503;
  if (mode === "unready" && request.url === "/readyz") response.statusCode = 503;
  response.end(mode);
});
setTimeout(() => server.listen(8080, "0.0.0.0"), mode === "slow" ? 6000 : 0);
