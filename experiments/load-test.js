import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  vus: __ENV.VUS ? parseInt(__ENV.VUS, 10) : 8,
  duration: __ENV.DURATION || "30s",
  thresholds: {
    http_req_duration: ["p(95)<500"],
  },
};

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8080";
const HOST_HEADER = __ENV.HOST_HEADER || "shop.aegis.localhost";

export default function () {
  const res = http.get(`${BASE_URL}/api/products`, {
    headers: { Host: HOST_HEADER },
  });
  check(res, {
    "status is 200": (r) => r.status === 200,
  });
  sleep(0.2);
}
