import http from "k6/http";
import { check } from "k6";
import { Counter } from "k6/metrics";

const hostHeader = __ENV.TARGET_HOST;
const targetUrl = __ENV.TARGET_URL || "http://127.0.0.1:8080/version";

const status503 = new Counter("wake_status_503");
const status200 = new Counter("wake_status_200");
const statusOther = new Counter("wake_status_other");

export const options = {
  scenarios: {
    burst_100: {
      executor: "per-vu-iterations",
      vus: 100,
      iterations: 1,
      maxDuration: "30s",
    },
  },
};

export default function () {
  const res = http.get(targetUrl, {
    headers: { Host: hostHeader, Accept: "application/json" },
    timeout: "20s",
  });

  check(res, {
    "status is 503 (waking) or 200 (ready)": (r) => r.status === 503 || r.status === 200,
    "503 has Retry-After": (r) => r.status !== 503 || Boolean(r.headers["Retry-After"]),
  });

  if (res.status === 503) status503.add(1);
  else if (res.status === 200) status200.add(1);
  else statusOther.add(1);
}

