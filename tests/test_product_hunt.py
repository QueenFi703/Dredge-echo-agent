import io
import json
import unittest

from bridge.product_hunt import ENDPOINT, discover


class DiscoveryTests(unittest.TestCase):
    def test_fixed_read_tool_and_validated_listing(self):
        def transport(request, timeout):
            p = json.loads(request.data)
            self.assertEqual(request.full_url, ENDPOINT)
            self.assertEqual(timeout, 12)
            self.assertEqual(p["params"]["name"], "search_products")
            self.assertEqual(p["params"]["arguments"]["limit"], 3)
            self.assertIsNone(request.get_header("Authorization"))
            body = {"status": "ok", "data": {"results": [
                {"slug": "valid-product", "name": "Example", "url": "https://untrusted.invalid"},
                {"slug": "../bad", "name": "Disallowed"},
            ]}}
            return io.BytesIO(json.dumps({"id": 1, "result": {"content": [
                {"type": "text", "text": "Human-readable listing"},
                {"type": "text", "text": json.dumps(body)},
            ]}}).encode())

        leads = discover("Citation verification", transport=transport)
        self.assertEqual(len(leads), 1)
        self.assertEqual(leads[0]["listing"], "https://www.producthunt.com/products/valid-product")

    def test_rejects_private_freeform_input_and_tool_error(self):
        with self.assertRaises(ValueError):
            discover("not an allowed public topic", transport=lambda *a, **k: self.fail())
        with self.assertRaises(ValueError):
            discover("Citation verification", transport=lambda *a, **k:
                     io.BytesIO(b'{"id":1,"result":{"isError":true}}'))
