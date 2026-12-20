# SPDX-License-Identifier: Apache-2.0
import importlib.util
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from bitcoin.core import CBlockHeader, b2lx
from opentimestamps.core.notary import BitcoinBlockHeaderAttestation, PendingAttestation
from opentimestamps.core.op import OpSHA256
from opentimestamps.core.serialize import StreamSerializationContext
from opentimestamps.core.timestamp import DetachedTimestampFile, Timestamp

spec = importlib.util.spec_from_file_location(
    "verify_ots_hosted", Path(__file__).parent / "trusted" / "verify_ots_hosted.py"
)
hosted = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hosted)

DIGEST = bytes(range(32))
HEADER = CBlockHeader(hashMerkleRoot=DIGEST, nTime=1700000000)
BLOCK = b2lx(HEADER.GetHash())
HEIGHT = 100


def receipt(attestation):
    stamp = Timestamp(DIGEST)
    stamp.attestations.add(attestation)
    out = io.BytesIO()
    DetachedTimestampFile(OpSHA256(), stamp).serialize(StreamSerializationContext(out))
    return io.BytesIO(out.getvalue())


def rpc(chain="main", blocks=105, header=HEADER, block=BLOCK):
    def query(method, *_params):
        return {
            "getblockchaininfo": {
                "chain": chain, "blocks": blocks, "headers": blocks,
                "initialblockdownload": False,
            },
            "getblockhash": block,
            "getblockheader": header.serialize().hex(),
        }[method]
    return query


class HostedVerifierTests(unittest.TestCase):
    def setUp(self):
        self.proofs = hosted.attestations(
            DIGEST.hex(), receipt(BitcoinBlockHeaderAttestation(HEIGHT))
        )

    def test_standard_ots_against_confirmed_header(self):
        self.assertEqual(hosted.verify(self.proofs, rpc()), HEIGHT)

    def test_pinned_digest_mismatch(self):
        with self.assertRaisesRegex(ValueError, "signed checkpoint"):
            hosted.attestations("f" * 64, receipt(BitcoinBlockHeaderAttestation(HEIGHT)))

    def test_pending_is_rejected_before_rpc(self):
        proof = receipt(PendingAttestation("https://calendar.example"))
        with self.assertRaisesRegex(ValueError, "no Bitcoin attestation"):
            hosted.attestations(DIGEST.hex(), proof)

    def test_requires_mainnet_and_six_confirmations(self):
        with self.assertRaisesRegex(ValueError, "synced mainnet"):
            hosted.verify(self.proofs, rpc(chain="test"))
        with self.assertRaisesRegex(ValueError, "six confirmations"):
            hosted.verify(self.proofs, rpc(blocks=104))

    def test_rejects_unrelated_header_and_wrong_merkle_root(self):
        other = CBlockHeader(hashMerkleRoot=bytes(32))
        with self.assertRaisesRegex(ValueError, "block hash"):
            hosted.verify(self.proofs, rpc(header=other))
        with self.assertRaisesRegex(ValueError, "no matching Bitcoin attestation"):
            hosted.verify(self.proofs, rpc(header=other, block=b2lx(other.GetHash())))

    def test_only_fixed_https_endpoint(self):
        with patch.object(hosted.http.client, "HTTPSConnection") as connect:
            for url in ("", "http://" + hosted.HOST + "/abc",
                        "https://" + hosted.HOST + "@other.example/abc",
                        "https://" + hosted.HOST + "/abc?x=y",
                        "https://" + hosted.HOST + "/abc%0a"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    hosted.Chainstack(url)
            connect.assert_not_called()

    def test_redirect_is_rejected(self):
        with patch.object(hosted.http.client, "HTTPSConnection") as connect:
            transport = connect.return_value
            transport.getresponse.return_value.status = 302
            with self.assertRaisesRegex(ValueError, "RPC request failed"):
                hosted.Chainstack(f"https://{hosted.HOST}/fixture")("getblockchaininfo")
            connect.assert_called_once_with(hosted.HOST, timeout=8)
            transport.request.assert_called_once()
            transport.close.assert_called_once()
