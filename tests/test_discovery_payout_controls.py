import copy
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "src"))

from paymos import (
    Catalog,
    ConflictError,
    Paymos,
    ProjectPaymentMethods,
    Rates,
    Response,
    WithdrawalEstimate,
    WithdrawalOptions,
    authorization_header,
)
from paymos.errors import api_error

CONTRACT = json.loads((pathlib.Path(__file__).parents[1] / "conformance" / "contract.json").read_text())


class DiscoveryAndPayoutControlsTests(unittest.TestCase):
    def test_contract_pins_30_operations(self):
        total = sum(len(ops) for ops in CONTRACT["resources"].values())
        self.assertEqual(30, total)

    def test_catalog_get_is_anonymous_and_accepts_unknown_future_values(self):
        response = copy.deepcopy(CONTRACT["vectors"]["catalog"]["get"]["response"])
        response["items"].append(
            {
                "currency": "EURC",
                "network": "FUTURE_L2_NET",
                "chain_id": 999999,
                "token_decimals": 6,
                "withdrawal_amount_precision": 6,
                "contract_address": None,
                "deposit_status": "future_deposit_status",
                "withdrawal_status": "future_withdrawal_status",
                "min_deposit": None,
                "min_withdrawal": "0.000001",
            }
        )
        calls = []
        clock_called = False

        def clock():
            nonlocal clock_called
            clock_called = True
            return 1700000000

        def transport(method, url, headers, body, _timeout):
            calls.append((method, url, dict(headers), body))
            return Response(200, json.dumps(response), {"Cache-Control": "public, max-age=60"})

        client = Paymos("pk_test_key", "sk_test_secret", transport=transport, max_retries=0, clock=clock)
        catalog: Catalog = client.catalog.get()

        self.assertFalse(clock_called)
        self.assertEqual("1.00", catalog["min_invoice_usd"])
        self.assertEqual("1000000.00", catalog["max_invoice_usd"])
        self.assertEqual(["USD", "EUR"], catalog["fiat_currencies"])
        self.assertEqual("FUTURE_L2_NET", catalog["items"][1]["network"])
        self.assertEqual("future_deposit_status", catalog["items"][1]["deposit_status"])
        self.assertEqual("future_withdrawal_status", catalog["items"][1]["withdrawal_status"])
        self.assertIsInstance(catalog["items"][0]["min_deposit"], str)

        method, url, headers, body = calls[0]
        self.assertEqual("GET", method)
        self.assertEqual("https://api.paymos.io/v1/catalog", url)
        self.assertIsNone(body)
        self.assertNotIn("Authorization", headers)
        self.assertNotIn("X-Request-Timestamp", headers)
        self.assertEqual("application/json", headers["Accept"])

    def test_rates_get_sorts_repeatable_filters_and_signs_query(self):
        response = CONTRACT["vectors"]["rates"]["get"]["response"]
        calls = []

        def transport(method, url, headers, body, _timeout):
            calls.append((method, url, dict(headers), body))
            return Response(200, json.dumps(response), {})

        client = Paymos(
            "pk_test_key",
            "sk_test_secret",
            transport=transport,
            max_retries=0,
            clock=lambda: 1700000000,
        )

        rates: Rates = client.rates.get(fiat=["USD", "EUR"], currency=["USDT", "USDC"])
        client.rates.get()

        self.assertEqual("1", rates["items"][0]["rate"])
        self.assertEqual(1766700000, rates["items"][0]["as_of"])

        expected_query = "?currency=USDC&currency=USDT&fiat=EUR&fiat=USD"
        method, url, headers, body = calls[0]
        self.assertEqual("GET", method)
        self.assertEqual(f"https://api.paymos.io/v1/rates{expected_query}", url)
        self.assertIsNone(body)
        self.assertEqual(
            authorization_header("pk_test_key", "sk_test_secret", "1700000000", "GET", "/v1/rates", expected_query, ""),
            headers["Authorization"],
        )
        self.assertEqual("1700000000", headers["X-Request-Timestamp"])
        self.assertEqual("https://api.paymos.io/v1/rates", calls[1][1])

    def test_projects_payment_methods_encodes_project_id_and_decodes_fields(self):
        response = CONTRACT["vectors"]["projects"]["payment_methods"]["response"]
        calls = []

        def transport(method, url, headers, body, _timeout):
            calls.append((method, url, dict(headers), body))
            return Response(200, json.dumps(response), {})

        client = Paymos(
            "pk_test_key",
            "sk_test_secret",
            transport=transport,
            max_retries=0,
            clock=lambda: 1700000000,
        )

        methods: ProjectPaymentMethods = client.projects.payment_methods("prj/a ?")

        self.assertEqual("prj_1", methods["project_id"])
        self.assertFalse(methods["is_test"])
        self.assertEqual("1.00", methods["min_invoice_usd"])
        self.assertEqual("1000000.00", methods["max_invoice_usd"])
        self.assertEqual("50000.00", methods["max_deposit_usd"])
        self.assertEqual(0, methods["customer_fee_percent"])
        self.assertEqual(1800, methods["payment_window_seconds"])
        self.assertEqual(["USD", "EUR"], methods["fiat_currencies"])
        self.assertEqual(6, methods["items"][0]["token_decimals"])
        self.assertEqual("1", methods["items"][0]["min_deposit"])

        self.assertEqual("https://api.paymos.io/v1/projects/prj%2Fa%20%3F/payment-methods", calls[0][1])
        self.assertIn("Authorization", calls[0][2])

        with self.assertRaises(ValueError):
            client.projects.payment_methods("   ")

    def test_withdrawals_options_estimate_max_fee_and_list_chain_fields(self):
        options_response = CONTRACT["vectors"]["withdrawals"]["options"]["response"]
        estimate_vector = CONTRACT["vectors"]["withdrawals"]["estimate"]
        estimate_response = {
            **estimate_vector["response"],
            "network": "FUTURE_CHAIN",
            "destination_state": "future_state",
            "blockers": ["whitelist_required", "future_policy_blocker"],
        }
        create_body = CONTRACT["vectors"]["withdrawals"]["create_controls"]["body"]
        list_response = {
            "items": [
                {
                    "withdrawal_id": "wdr_1",
                    "external_order_id": "payout-order-1",
                    "status": "completed",
                    "is_final": True,
                    "is_test": False,
                    "amount": "10",
                    "fee": "0.85",
                    "currency": "USDT",
                    "network": "TRC20",
                    "destination_address": "TLa2f6VPqDgRE67v1736s7bJ8Ray5wYjU7",
                    "tx_hash": "0xdeadbeef",
                    "explorer_url": "https://tronscan.org/#/transaction/0xdeadbeef",
                    "created_at": 1766700000,
                    "completed_at": 1766700060,
                }
            ],
            "next_cursor": None,
        }
        queue = [
            Response(200, json.dumps(options_response), {}),
            Response(200, json.dumps(estimate_response), {}),
            Response(200, json.dumps(estimate_response), {}),
            Response(201, '{"withdrawal_id":"wdr_1"}', {}),
            Response(201, '{"withdrawal_id":"wdr_2"}', {}),
            Response(200, json.dumps(list_response), {}),
        ]
        calls = []

        def transport(method, url, headers, body, _timeout):
            calls.append((method, url, dict(headers), body))
            return queue.pop(0)

        client = Paymos(
            "rk_test_key",
            "sk_test_secret",
            transport=transport,
            max_retries=0,
            clock=lambda: 1700000000,
        )

        options: WithdrawalOptions = client.withdrawals.options()
        self.assertFalse(options["is_test"])
        self.assertEqual("0.85", options["items"][0]["fee"])
        self.assertEqual("1.7", options["items"][0]["cold_destination_fee"])
        self.assertEqual("50000.00", options["limits"]["max_amount_usd"])
        self.assertEqual(19, options["limits"]["free_slots"])

        estimate: WithdrawalEstimate = client.withdrawals.estimate(
            currency=estimate_vector["body"]["currency"],
            network=estimate_vector["body"]["network"],
            destination_address=estimate_vector["body"]["destination_address"],
            amount=estimate_vector["body"]["amount"],
        )
        self.assertEqual("FUTURE_CHAIN", estimate["network"])
        self.assertEqual("future_state", estimate["destination_state"])
        self.assertEqual(["whitelist_required", "future_policy_blocker"], estimate["blockers"])
        self.assertEqual("11.7", estimate["total_debit"])
        self.assertEqual(estimate_vector["body"], json.loads(calls[1][3].decode("utf-8")))

        client.withdrawals.estimate(currency="USDT", network="TRC20")
        self.assertEqual({"currency": "USDT", "network": "TRC20"}, json.loads(calls[2][3].decode("utf-8")))

        client.withdrawals.create(
            destination_address=create_body["destination_address"],
            network=create_body["network"],
            currency=create_body["currency"],
            amount=create_body["amount"],
            external_order_id=create_body["external_order_id"],
            max_fee=create_body["max_fee"],
        )
        self.assertEqual(create_body, json.loads(calls[3][3].decode("utf-8")))

        client.withdrawals.create(
            destination_address=create_body["destination_address"],
            network=create_body["network"],
            currency=create_body["currency"],
            amount=create_body["amount"],
            external_order_id="payout-order-2",
            max_fee=None,
        )
        self.assertNotIn("max_fee", json.loads(calls[4][3].decode("utf-8")))

        page = client.withdrawals.list()
        self.assertEqual("0xdeadbeef", page["items"][0]["tx_hash"])
        self.assertEqual("https://tronscan.org/#/transaction/0xdeadbeef", page["items"][0]["explorer_url"])

        self.assertEqual("https://api.paymos.io/v1/withdrawals/options", calls[0][1])
        self.assertEqual("https://api.paymos.io/v1/withdrawals/estimate", calls[1][1])

        with self.assertRaises(TypeError):
            client.withdrawals.create(
                destination_address=create_body["destination_address"],
                network=create_body["network"],
                currency=create_body["currency"],
                amount=create_body["amount"],
                external_order_id="payout-order-float",
                max_fee=1.5,  # type: ignore[arg-type]
            )

    def test_problem_details_409_conflict_extensions(self):
        fee_vector = CONTRACT["vectors"]["problem_details"]["withdrawal_fee_exceeded"]
        fee_err = api_error(409, json.dumps(fee_vector))
        self.assertIsInstance(fee_err, ConflictError)
        self.assertEqual("withdrawal_fee_exceeded", fee_err.code)
        self.assertEqual("1.7", fee_err.actual_fee)
        self.assertEqual("1.0", fee_err.max_fee)
        self.assertIsNone(fee_err.existing_withdrawal_id)
        self.assertEqual([], fee_err.conflicting_fields)

        conflict_vector = CONTRACT["vectors"]["problem_details"]["withdrawal_idempotency_conflict"]
        conflict_err = api_error(409, json.dumps(conflict_vector))
        self.assertIsInstance(conflict_err, ConflictError)
        self.assertEqual("withdrawal_idempotency_conflict", conflict_err.code)
        self.assertEqual("wdr_74BPZFhr9qy9Uz2fbRkdJX", conflict_err.existing_withdrawal_id)
        self.assertEqual(["amount", "network"], conflict_err.conflicting_fields)
        self.assertIsNone(conflict_err.actual_fee)
        self.assertIsNone(conflict_err.max_fee)


if __name__ == "__main__":
    unittest.main()
