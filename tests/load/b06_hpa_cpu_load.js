import http from "k6/http";
import { check } from "k6";

const hostHeader = __ENV.TARGET_HOST;
const targetUrl = __ENV.TARGET_URL || "http://127.0.0.1:8080/cpu?ms=180";

export const options = {
  stages: [
    { duration: "10s", target: 4 },
    { duration: "60s", target: 12 },
    { duration: "15s", target: 0 },
  ],
};

export default function () {
  const res = http.get(targetUrl, {
    headers: { Host: hostHeader },
    timeout: "10s",
  });
  check(res, { "status is 200": (r) => r.status === 200 });
}

