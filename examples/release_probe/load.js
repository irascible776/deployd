import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter } from 'k6/metrics';
const responses = new Counter('release_responses');
export const options = { vus: 3, duration: '4m' };
export default function () {
  const r = http.get(__ENV.TARGET, {timeout:'3s'});
  const known = ['v1','v2','slow'].includes(r.body);
  responses.add(1, {version: known ? r.body : 'unexpected'});
  check(r, {'healthy release': () => r.status === 200 && known});
  sleep(0.25);
}
