import http from "k6/http";
import { check } from "k6";
import { Counter } from "k6/metrics";

const hostHeader = __ENV.TARGET_HOST;
const targetUrl = __ENV.TARGET_URL || "http://127.0.0.1:8080/version";
const duration = __ENV.DURATION || "45s";
const rate = Number(__ENV.RATE || "10");

const versionV1 = new Counter("version_v1_responses");
const versionV2 = new Counter("version_v2_responses");
const versionV3 = new Counter("version_v3_responses");
const non200Responses = new Counter("non_200_responses");

export const options = {
  scenarios: {
    continuous_availability: {
      executor: "constant-arrival-rate",
      rate,
      timeUnit: "1s",
      duration,
      preAllocatedVUs: 10,
      maxVUs: 40,
    },
  },
};

export default function () {
  const res = http.get(targetUrl, {
    headers: { Host: hostHeader },
    timeout: "5s",
  });

  const ok = check(res, { "status is 200": (r) => r.status === 200 });
  if (!ok) {
    non200Responses.add(1);
    return;
  }

  try {
    const body = res.json();
    if (body.version === "v1") versionV1.add(1);
    else if (body.version === "v2") versionV2.add(1);
    else if (body.version === "v3") versionV3.add(1);
  } catch (_err) {
    non200Responses.add(1);
  }
}

