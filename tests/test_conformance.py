import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "src"))

from paymos import (
    VERSION,
    InvoiceProduct,
    InvoiceProductRequired,
    Paymos,
    PaymosError,
    RateLimitError,
    Response,
    UnavailableError,
    WebhookVerifier,
    authorization_header,
    build_query,
)
from paymos.errors import api_error
from paymos.models import Order

CONTRACT = json.loads((pathlib.Path(__file__).parents[1] / "conformance" / "contract.json").read_text())


class ConformanceTests(unittest.TestCase):
    def test_signing_vectors(self):
        post = CONTRACT["vectors"]["post_signing"]
        self.assertEqual(
            post["authorization"],
            authorization_header(
                post["api_key"],
                post["api_secret"],
                post["timestamp"],
                post["method"],
                post["path"],
                post["query"],
                post["body"],
            ),
        )
        get = CONTRACT["vectors"]["get_query_signing"]
        self.assertEqual(
            get["query"], build_query({"status": ["paid_over", "paid"], "project_id": "prj/a", "limit": 50})
        )
        # An absent body signs an EMPTY last segment, never sha256(""). This vector is a POST, so
        # an SDK that shortcuts on the method ("only GET is empty") fails here.
        empty = CONTRACT["vectors"]["post_empty_body_signing"]
        self.assertEqual(
            empty["authorization"],
            authorization_header(
                empty["api_key"],
                empty["api_secret"],
                empty["timestamp"],
                empty["method"],
                empty["path"],
                empty["query"],
                empty["body"],
            ),
        )

    def test_webhook_vector(self):
        vector = CONTRACT["vectors"]["webhook"]
        verifier = WebhookVerifier(vector["secret"], vector["tolerance_seconds"])
        self.assertTrue(verifier.verify(vector["header"], vector["raw_body"], vector["now"]))
        event = verifier.construct_event(vector["header"], vector["raw_body"], vector["now"])
        self.assertEqual("evt_123", event["event_id"])
        self.assertEqual(1700000000, event["occurred_at"])
        self.assertFalse(
            verifier.verify(
                vector["header"].replace("t=1700000000", "t=1700000000,t=1700000000"), vector["raw_body"], vector["now"]
            )
        )

    def test_signed_ton_webhook_versions_preserve_fields(self):
        fixtures = CONTRACT["vectors"]["ton_webhooks"]
        self.assertEqual(16, len(fixtures["vectors"]))
        self.assertEqual(16, len({vector["name"] for vector in fixtures["vectors"]}))
        self.assertEqual({1, 2}, {vector["version"] for vector in fixtures["vectors"]})
        verifier = WebhookVerifier(fixtures["secret"])
        for vector in fixtures["vectors"]:
            with self.subTest(vector=vector["name"]):
                self.assertEqual(2 if vector["name"].endswith("_v2") else 1, vector["version"])
                self.assertTrue(verifier.verify(vector["header"], vector["raw_body"], fixtures["now"]))
                event = verifier.construct_event(vector["header"], vector["raw_body"], fixtures["now"])
                self.assertEqual(vector["event_id"], event["event_id"])
                self.assertEqual(vector["event_type"], event["event_type"])
                self.assertEqual(vector["version"], event["version"])
                self.assertEqual(fixtures["now"], event["occurred_at"])
                for expected in vector["expect"]:
                    value = event["data"]
                    for part in expected["path"]:
                        value = value[part]
                    self.assertEqual(expected["value"], value)
                self.assertFalse(verifier.verify(vector["header"], vector["raw_body"] + " ", fixtures["now"]))

    def test_refund_keeps_legacy_optional_fields_without_weakening_identity(self):
        from paymos.models import Refund

        self.assertTrue({"type", "project_id"}.issubset(Refund.__optional_keys__))
        self.assertTrue({"type", "project_id"}.isdisjoint(Refund.__required_keys__))
        self.assertTrue(
            {"withdrawal_id", "invoice_id", "mode", "external_order_id", "amount"}.issubset(Refund.__required_keys__)
        )

    def test_invalid_refund_simulation_does_not_call_transport(self):
        calls = []

        def transport(*args):
            calls.append(args)
            return Response(200, "{}", {})

        client = Paymos("pk", "sk", transport=transport)
        for status in ("", "created", "COMPLETED"):
            with self.assertRaises(ValueError):
                client.refunds.simulate("wdr_1", status)
        self.assertEqual([], calls)

    def test_complete_resource_routes(self):
        calls = []

        def transport(method, url, headers, body, timeout):
            calls.append((method, url, body.decode() if body else None, headers["User-Agent"], dict(headers)))
            return Response(200, '{"items":[],"next_cursor":null}', {})

        client = Paymos("pk_test_key", "sk_test_secret", transport=transport, max_retries=0, clock=lambda: 1700000000)
        client.system.time()
        client.invoices.create(project_id="prj_1", amount="10.00", currency="USD", external_order_id="order_1")
        client.invoices.get("inv/1")
        client.invoices.list(limit=1)
        client.invoices.cancel("inv_1", "reason")
        client.invoices.confirm_payment("inv_1", "USDT", "tron")
        client.invoices.simulate_payment("inv_1", "paid")
        client.withdrawals.create(
            destination_address="address", network="TRC20", currency="USDT", amount="5.00", external_order_id="w_1"
        )
        client.withdrawals.get("wdr_1")
        client.withdrawals.list(limit=1)
        client.withdrawals.cancel("wdr_1", "reason")
        client.withdrawals.simulate_completion("wdr_1")
        client.balances.get()
        self.assertEqual(
            [
                ("GET", "/v1/time"),
                ("POST", "/v1/invoices"),
                ("GET", "/v1/invoices/inv%2F1"),
                ("GET", "/v1/invoices?limit=1"),
                ("POST", "/v1/invoices/inv_1/cancel"),
                ("POST", "/v1/invoices/inv_1/confirm-payment"),
                ("POST", "/v1/sandbox/invoices/inv_1/simulate-payment"),
                ("POST", "/v1/withdrawals"),
                ("GET", "/v1/withdrawals/wdr_1"),
                ("GET", "/v1/withdrawals?limit=1"),
                ("POST", "/v1/withdrawals/wdr_1/cancel"),
                ("POST", "/v1/sandbox/withdrawals/wdr_1/simulate-completion"),
                ("GET", "/v1/balances"),
            ],
            [(method, url.removeprefix("https://api.paymos.io")) for method, url, _body, _agent, _headers in calls],
        )
        self.assertTrue(all(call[3] == f"paymos-python/{VERSION}" for call in calls))
        # C8-07: GET /v1/time must be anonymous (no Authorization or X-Request-Timestamp headers).
        self.assertNotIn("Authorization", calls[0][4])
        self.assertNotIn("X-Request-Timestamp", calls[0][4])
        create_body = json.loads(calls[1][2])
        self.assertEqual(
            {"project_id": "prj_1", "amount": "10.00", "currency": "USD", "external_order_id": "order_1"}, create_body
        )

    def test_empty_or_whitespace_ids_raise_value_error_before_http(self):
        calls = []

        def transport(*args):
            calls.append(args)
            return Response(200, "{}", {})

        client = Paymos("pk_test_key", "sk_test_secret", transport=transport, max_retries=0)
        for blank in ("", "   ", "\t\n"):
            with self.subTest(blank=repr(blank)):
                for call in (
                    lambda b=blank: client.invoices.get(b),
                    lambda b=blank: client.invoices.cancel(b, "reason"),
                    lambda b=blank: client.invoices.confirm_payment(b, "USDT", "TRC20"),
                    lambda b=blank: client.invoices.simulate_payment(b, "paid"),
                    lambda b=blank: client.withdrawals.get(b),
                    lambda b=blank: client.withdrawals.cancel(b, "reason"),
                    lambda b=blank: client.withdrawals.simulate_completion(b),
                    lambda b=blank: client.refunds.get(b),
                    lambda b=blank: client.refunds.simulate(b, "completed"),
                    lambda b=blank: client.payment_channels.get(b),
                    lambda b=blank: client.payment_channels.block(b),
                    lambda b=blank: client.payment_channels.unblock(b),
                    lambda b=blank: client.payment_channels.simulate_deposit(
                        b, amount="10.00", currency="USDT", network="TRC20"
                    ),
                    lambda b=blank: client.payment_channel_deposits.get(b),
                    lambda b=blank: client.projects.payment_methods(b),
                ):
                    with self.assertRaises(ValueError):
                        call()
        self.assertEqual([], calls)

    def test_problem_details_uses_top_level_code(self):
        vector = CONTRACT["vectors"]["problem_details"]["multi"]
        error = api_error(400, json.dumps(vector))

        self.assertEqual("validation_failed", error.code)
        self.assertIsNone(error.field)
        self.assertEqual("field_required", error.errors[0]["code"])

    def test_retry_and_error_contract(self):
        responses = [Response(429, '{"detail":"slow down"}', {"Retry-After": "0"}), Response(200, "{}", {})]
        sleeps = []
        client = Paymos("pk", "sk", transport=lambda *_args: responses.pop(0), sleep=sleeps.append, base_delay=0)
        self.assertEqual(
            {}, client.invoices.create(project_id="prj_1", amount="10.00", currency="USD", external_order_id="order_1")
        )
        self.assertEqual(1, len(sleeps))

        attempts = []

        def unavailable(*_args):
            attempts.append(1)
            return Response(503, '{"errors":[{"code":"temporarily_unavailable","field":null,"message":"retry"}]}', {})

        client = Paymos("pk", "sk", transport=unavailable, sleep=lambda _delay: None)
        with self.assertRaises(RateLimitError):
            Paymos("pk", "sk", transport=lambda *_args: Response(429, "{}", {}), max_retries=0).invoices.create(
                project_id="prj_1", amount="10.00", currency="USD", external_order_id="order_1"
            )
        with self.assertRaises(UnavailableError):
            client.invoices.create(project_id="prj_1", amount="10.00", currency="USD", external_order_id="order_1")
        self.assertEqual(1, len(attempts), "POST must not retry a generic 503")

    def test_cursor_repetition_is_rejected(self):
        pages = iter(
            [
                Response(200, '{"items":[{"invoice_id":"one"}],"next_cursor":"same"}', {}),
                Response(200, '{"items":[],"next_cursor":"same"}', {}),
            ]
        )
        client = Paymos("pk", "sk", transport=lambda *_args: next(pages), max_retries=0)
        iterator = client.invoices.iterate(max_pages=3)
        self.assertEqual("one", next(iterator)["invoice_id"])
        with self.assertRaises(PaymosError):
            next(iterator)

    def test_query_rejects_non_contract_scalar_types(self):
        with self.assertRaises(ValueError):
            build_query({"limit": 1.5})
        with self.assertRaises(ValueError):
            build_query({"limit": True})

    def test_invoice_products_model_exports_and_wire_conformance(self):
        self.assertEqual({"title", "quantity", "unit_amount"}, InvoiceProductRequired.__required_keys__)
        self.assertEqual({"title", "quantity", "unit_amount"}, InvoiceProduct.__required_keys__)
        self.assertEqual({"description"}, InvoiceProduct.__optional_keys__)
        self.assertIn("products", Order.__optional_keys__)

        vectors = CONTRACT["vectors"]["invoices"]
        responses = [
            Response(201, json.dumps(vectors["create_single_product"]["response"]), {}),
            Response(201, json.dumps(vectors["create_multi_product"]["response"]), {}),
            Response(201, json.dumps(vectors["create_multi_product"]["response"]), {}),
            Response(201, json.dumps(vectors["legacy_without_products"]["response"]), {}),
            Response(201, json.dumps(vectors["null_products"]["response"]), {}),
        ]
        captured_bodies = []

        def transport(method, url, headers, body, timeout):
            captured_bodies.append(json.loads(body.decode("utf-8")) if body else None)
            return responses.pop(0)

        client = Paymos("pk_test_key", "sk_test_secret", transport=transport, max_retries=0, clock=lambda: 1700000000)

        single_body = vectors["create_single_product"]["body"]
        single_products: list[InvoiceProduct] = [
            {
                "title": "Studio Pro",
                "description": "One-month access",
                "quantity": 2,
                "unit_amount": "24.50",
            }
        ]
        single_invoice = client.invoices.create(
            project_id=single_body["project_id"],
            amount=single_body["amount"],
            currency=single_body["currency"],
            external_order_id=single_body["external_order_id"],
            products=single_products,
        )
        self.assertEqual(single_body, captured_bodies[0])
        self.assertEqual(
            vectors["create_single_product"]["response"]["order"]["products"],
            single_invoice["order"]["products"],
        )

        multi_body = vectors["create_multi_product"]["body"]
        multi_invoice = client.invoices.create(
            project_id=multi_body["project_id"],
            amount=multi_body["amount"],
            currency=multi_body["currency"],
            external_order_id=multi_body["external_order_id"],
            products=[
                single_products[0],
                {"title": "Priority Support", "quantity": 1, "unit_amount": "12.00"},
            ],
        )
        self.assertEqual(multi_body, captured_bodies[1])
        self.assertEqual(
            vectors["create_multi_product"]["response"]["order"]["products"],
            multi_invoice["order"]["products"],
        )

        nullable_item: InvoiceProduct = {
            "title": "Priority Support",
            "description": None,
            "quantity": 1,
            "unit_amount": "12.00",
        }
        client.invoices.create(
            project_id=multi_body["project_id"],
            amount=multi_body["amount"],
            currency=multi_body["currency"],
            external_order_id=multi_body["external_order_id"],
            products=[single_products[0], nullable_item],
        )
        self.assertEqual(multi_body, captured_bodies[2])
        self.assertEqual({"title", "quantity", "unit_amount"}, set(captured_bodies[2]["products"][1].keys()))
        self.assertIsNone(nullable_item["description"])

        legacy_body = vectors["legacy_without_products"]["body"]
        legacy_invoice = client.invoices.create(
            project_id=legacy_body["project_id"],
            amount=legacy_body["amount"],
            currency=legacy_body["currency"],
            external_order_id=legacy_body["external_order_id"],
        )
        self.assertEqual(legacy_body, captured_bodies[3])
        self.assertNotIn("products", captured_bodies[3])
        self.assertNotIn("products", legacy_invoice["order"])

        null_body = vectors["null_products"]["body"]
        null_invoice = client.invoices.create(
            project_id=null_body["project_id"],
            amount=null_body["amount"],
            currency=null_body["currency"],
            external_order_id=null_body["external_order_id"],
            products=None,
        )
        self.assertNotIn("products", captured_bodies[4])
        self.assertNotIn("products", null_invoice["order"])

    def test_iterate_rejects_non_adjacent_cursor_cycle(self):
        pages = [
            Response(200, json.dumps({"items": [{"invoice_id": "inv_1"}], "next_cursor": "cur_a"}), {}),
            Response(200, json.dumps({"items": [{"invoice_id": "inv_2"}], "next_cursor": "cur_b"}), {}),
            Response(200, json.dumps({"items": [{"invoice_id": "inv_3"}], "next_cursor": "cur_a"}), {}),
        ]
        calls = 0

        def transport(method, url, headers, body, timeout):
            nonlocal calls
            page = pages[calls]
            calls += 1
            return page

        client = Paymos("pk_test_key", "sk_test_secret", transport=transport, max_retries=0, clock=lambda: 1700000000)
        with self.assertRaises(PaymosError):
            list(client.invoices.iterate(max_pages=10))
        self.assertEqual(3, calls)


if __name__ == "__main__":
    unittest.main()
