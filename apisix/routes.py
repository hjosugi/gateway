"""Configure the two sample routes via the local APISIX Admin API."""

import json
import os
import time
from argparse import ArgumentParser
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def put_route(name, uri, plugins):
    route = {
        "uri": uri,
        "methods": ["GET"],
        "upstream": {"type": "roundrobin", "nodes": {"catalog:8000": 1}},
        "plugins": plugins,
    }
    request = Request(
        f"http://127.0.0.1:9180/apisix/admin/routes/{name}",
        method="PUT",
        data=json.dumps(route).encode(),
        headers={
            "X-API-KEY": os.environ["APISIX_ADMIN_KEY"],
            "Content-Type": "application/json",
        },
    )
    deadline = time.monotonic() + 45
    while True:
        try:
            with urlopen(request, timeout=3) as response:
                print(f"PUT {uri} -> {response.status}")
                return
        except HTTPError as error:
            raise SystemExit(f"Admin API {error.code}: {error.read().decode()}") from error
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)


def set_featured(product_id):
    put_route(
        "featured",
        "/featured",
        {"proxy-rewrite": {"uri": f"/products/{product_id}"}},
    )
    # etcd acknowledges the write before every data-plane worker has seen it.
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with urlopen("http://127.0.0.1:9080/featured", timeout=2) as response:
                if json.load(response)["id"] == product_id:
                    print(f"GET /featured -> product {product_id}")
                    return
        except OSError:
            pass
        time.sleep(0.2)
    raise SystemExit(f"Timed out waiting for /featured to return product {product_id}")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("product", nargs="?", type=int, choices=(42, 43))
    args = parser.parse_args()
    if args.product is None:
        put_route("products", "/products/*", {})
    set_featured(args.product or 42)
