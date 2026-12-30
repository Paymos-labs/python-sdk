import hashlib
import hmac
import json
import pathlib
import sys
import unittest
from typing import cast

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "src"))

from paymos import PaymentChannelDeposit, SignatureMismatchError, WebhookVerifier

SECRET = "whsec_test_secret"


def _signature_header(secret: str, timestamp: int, raw_body: bytes) -> str:
    """The same "timestamp.body" HMAC construction `WebhookVerifier.assert_valid` verifies with."""
    digest = hmac.new(secret.encode("utf-8"), f"{timestamp}".encode("ascii") + b"." + raw_body, hashlib.sha256)
    return f"t={timestamp},v1={digest.hexdigest()}"


class WebhookPaymentChannelDepositTests(unittest.TestCase):
    def test_confirmed_deposit_round_trips_into_the_deposit_model(self):
        """A `payment_channel.deposit.confirmed` webhook carries the full deposit wire shape as
        `data`, so the same model the deposit feed decodes must survive `construct_event`
        unchanged. This is a native-TRX deposit — no contract, no attributable payer address, no
        explorer link minted yet — so `contract_address`, `source_address`, `explorer_url` and
        `first_included_block_timestamp` are OMITTED from the JSON below, never sent as null,
        and must stay absent (not merely `None`) after decoding.

        This is not one of the shared conformance vectors in conformance/contract.json (that
        vector is an `invoice.paid` body), so the signature is computed here the same way
        WebhookVerifier.assert_valid verifies one, proving the real signed-and-verified path
        rather than a bare `json.loads`.
        """
        timestamp = 1700000000
        raw_body = json.dumps(
            {
                "event_id": "evt_2",
                "event_type": "payment_channel.deposit.confirmed",
                "version": 1,
                "occurred_at": timestamp,
                "data": {
                    "id": "pcd_9",
                    "payment_channel_id": "pc_1",
                    "project_id": "prj_1",
                    "payment_channel_external_id": "customer-42",
                    "status": "confirmed",
                    "is_final": True,
                    "is_test": False,
                    "currency": "TRX",
                    "network": "TRC20",
                    "chain_id": 728126428,
                    "gross": "100.00",
                    "fee": "1.00",
                    "net": "99.00",
                    "applied_fee_percent": 1,
                    "customer_fee_percent": 0,
                    "tx_hash": "9a2f1c",
                    "transfer_id": "trf_1",
                    "destination_address": "TChannelAddress",
                    "block_height": 60000000,
                    "created_at": 1700000000,
                    "updated_at": 1700000100,
                    "confirmed_at": 1700000100,
                },
            }
        )
        header = _signature_header(SECRET, timestamp, raw_body.encode("utf-8"))

        event = WebhookVerifier(SECRET).construct_event(header, raw_body, timestamp)

        self.assertEqual("payment_channel.deposit.confirmed", event["event_type"])
        deposit = cast(PaymentChannelDeposit, event["data"])

        self.assertTrue(deposit["is_final"])

        # Money survives as decimal strings, all the way through — never a float.
        for amount in (deposit["gross"], deposit["fee"], deposit["net"]):
            self.assertIsInstance(amount, str)
        self.assertEqual("100.00", deposit["gross"])
        self.assertEqual("1.00", deposit["fee"])
        self.assertEqual("99.00", deposit["net"])

        # Absent stays absent: a native-coin deposit's optionals are missing keys, not None values.
        for key in ("contract_address", "source_address", "explorer_url", "first_included_block_timestamp"):
            self.assertNotIn(key, deposit)

    def test_unicode_or_oversized_timestamp_raises_signature_mismatch_not_value_error(self):
        verifier = WebhookVerifier(SECRET)
        raw_body = b'{"event_id":"evt_1"}'
        sig = "0" * 64
        for header in (
            f"t=\u00b2,v1={sig}",
            f"t=\u0661\u0662\u0663,v1={sig}",
            f"t={'9' * 5000},v1={sig}",
            f"t=1700000000,t=\u00b2,v1={sig}",
        ):
            with self.subTest(header=header[:24]):
                with self.assertRaises(SignatureMismatchError):
                    verifier.assert_valid(header, raw_body, now=1700000000)
                with self.assertRaises(SignatureMismatchError):
                    verifier.construct_event(header, raw_body, now=1700000000)
                self.assertFalse(verifier.verify(header, raw_body, now=1700000000))

    def test_non_ascii_v1_and_non_str_header_raise_signature_mismatch_not_type_error(self):
        verifier = WebhookVerifier(SECRET)
        timestamp = 1700000000
        raw_body = b'{"event_id":"evt_1","event_type":"invoice.paid","version":1,"occurred_at":1700000000,"data":{}}'
        non_ascii_sig = "\u00e9" * 64
        bad_header = f"t={timestamp},v1={non_ascii_sig}"

        with self.assertRaises(SignatureMismatchError):
            verifier.assert_valid(bad_header, raw_body, now=timestamp)
        with self.assertRaises(SignatureMismatchError):
            verifier.construct_event(bad_header, raw_body, now=timestamp)
        self.assertFalse(verifier.verify(bad_header, raw_body, now=timestamp))

        # A valid rotated signature after a non-ASCII 64-char candidate still verifies cleanly.
        valid_header = _signature_header(SECRET, timestamp, raw_body)
        valid_v1 = valid_header.split(",v1=", 1)[1]
        self.assertTrue(verifier.verify(f"t={timestamp},v1={non_ascii_sig},v1={valid_v1}", raw_body, now=timestamp))

        # Non-string headers must fail closed with SignatureMismatchError rather than str() coercion.
        for non_str in (None, 123, valid_header.encode("utf-8")):
            with self.subTest(header_type=type(non_str).__name__):
                with self.assertRaises(SignatureMismatchError):
                    verifier.assert_valid(non_str, raw_body, now=timestamp)  # type: ignore[arg-type]
                self.assertFalse(verifier.verify(non_str, raw_body, now=timestamp))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
