"""End-to-end checks for the Compose network. Run with docker compose run --rm check."""

import json
import time
import unittest
from http.client import HTTPConnection, HTTPException

from routes import set_featured


KONG = "kong:8000"
APISIX = "apisix:9080"
KRAKEND = "krakend:8080"
TYK = "tyk:8080"
NOTEBOOK = {"id": 42, "name": "Notebook", "price_yen": 480}
PENCIL = {"id": 43, "name": "Pencil", "price_yen": 120}


def get(address, path, headers=None):
    connection = HTTPConnection(address, timeout=4)
    try:
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def setUpModule():
    # Compose's service_started condition does not guarantee the API is listening.
    for gateway in (KONG, APISIX, KRAKEND, TYK):
        deadline = time.monotonic() + 45
        while True:
            try:
                status, _, body = get(gateway, "/products/42")
                if status == 200:
                    break
                reason = f"HTTP {status}: {body[:200]!r}"
            except (OSError, HTTPException) as error:
                reason = str(error)
            if time.monotonic() >= deadline:
                raise RuntimeError(f"{gateway} did not become ready: {reason}")
            time.sleep(0.5)


class GatewayTest(unittest.TestCase):
    def expect(self, gateway, path, status, data=None, headers=None):
        actual, response_headers, body = get(gateway, path, headers)
        self.assertEqual(actual, status, f"{gateway}{path}: {body[:200]!r}")
        if data is not None:
            self.assertEqual(json.loads(body), data, f"{gateway}{path}")
        return response_headers

    def test_all_gateways_forward_products_and_missing_ids(self):
        for gateway in (KONG, APISIX, KRAKEND, TYK):
            with self.subTest(gateway=gateway):
                self.expect(gateway, "/products/42", 200, NOTEBOOK)
                self.expect(gateway, "/products/43", 200, PENCIL)
                self.expect(gateway, "/products/999", 404, {"error": "not found"})

    def test_kong_header_key_only(self):
        path = "/private/products/42"
        self.expect(KONG, path, 401)
        self.expect(KONG, path, 401, headers={"X-Demo-Key": "wrong"})
        self.expect(KONG, path + "?X-Demo-Key=notebook-demo", 401)
        self.expect(KONG, path, 200, NOTEBOOK, {"X-Demo-Key": "notebook-demo"})

    def test_apisix_live_route_update(self):
        self.expect(APISIX, "/featured", 200, NOTEBOOK)
        try:
            set_featured(43)
            self.expect(APISIX, "/featured", 200, PENCIL)
            self.expect(APISIX, "/products/42", 200, NOTEBOOK)
        finally:
            set_featured(42)
        self.expect(APISIX, "/featured", 200, NOTEBOOK)

    def test_krakend_complete_partial_and_failed_aggregation(self):
        self.expect("inventory:8000", "/stock/43", 503, {"error": "inventory unavailable"})
        complete = {"product": NOTEBOOK, "stock": {"quantity": 7}}
        headers = self.expect(KRAKEND, "/summary/42", 200, complete)
        self.assertEqual(headers.get("X-Krakend-Completed"), "true")
        headers = self.expect(KRAKEND, "/summary/43", 200, {"product": PENCIL})
        self.assertEqual(headers.get("X-Krakend-Completed"), "false")
        headers = self.expect(KRAKEND, "/summary/999", 500)
        self.assertEqual(headers.get("X-Krakend-Completed"), "false")

    def test_tyk_limit_shared_by_product_ids_and_recovery(self):
        # Let any previous run's five-second window expire.
        time.sleep(5.2)
        self.expect(TYK, "/limited/products/42", 200, NOTEBOOK)
        self.expect(TYK, "/limited/products/43", 200, PENCIL)
        self.expect(TYK, "/limited/products/42", 429)
        self.expect(TYK, "/products/42", 200, NOTEBOOK)
        time.sleep(5.2)
        self.expect(TYK, "/limited/products/42", 200, NOTEBOOK)


if __name__ == "__main__":
    unittest.main(verbosity=2)
