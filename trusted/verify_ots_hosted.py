# SPDX-License-Identifier: Apache-2.0
"""Verify an existing detached receipt against a configured Chainstack node."""
import http.client
import json
import os
import re
import sys
from urllib.parse import urlsplit

from bitcoin.core import CBlockHeader, b2lx
from opentimestamps.core.notary import BitcoinBlockHeaderAttestation, VerificationError
from opentimestamps.core.op import OpSHA256
from opentimestamps.core.serialize import StreamDeserializationContext
from opentimestamps.core.timestamp import DetachedTimestampFile

HOST = "bitcoin-mainnet.core.chainstack.com"
MAX_REPLY = 64 * 1024
MAX_ATTESTATIONS = 32
CONFIRMATIONS = 6


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Chainstack:
    def __init__(self, endpoint):
        url = urlsplit(endpoint)
        require(
            endpoint.startswith(f"https://{HOST}/")
            and url.scheme == "https"
            and url.netloc == HOST
            and re.fullmatch(r"/[A-Za-z0-9_-]{1,256}/?", url.path)
            and not url.query
            and not url.fragment,
            "expected a private Chainstack Bitcoin mainnet HTTPS endpoint",
        )
        self._path = url.path

    def __call__(self, method, *params):
        # No redirect handling, proxy environment, or URLs supplied by a receipt.
        connection = http.client.HTTPSConnection(HOST, timeout=8)
        try:
            connection.request(
                "POST",
                self._path,
                json.dumps({"jsonrpc": "1.0", "id": 1, "method": method, "params": params}),
                {"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            require(response.status == 200, "Bitcoin RPC request failed")
            raw = response.read(MAX_REPLY + 1)
            require(len(raw) <= MAX_REPLY, "Bitcoin RPC response too large")
            reply = json.loads(raw)
            require(
                isinstance(reply, dict) and reply.get("id") == 1
                and reply.get("error") is None and "result" in reply,
                "Bitcoin RPC returned an invalid response",
            )
            return reply["result"]
        finally:
            connection.close()


def attestations(digest, receipt):
    require(re.fullmatch(r"[a-f0-9]{64}", digest), "invalid checkpoint digest")
    detached = DetachedTimestampFile.deserialize(StreamDeserializationContext(receipt))
    require(
        type(detached.file_hash_op) is OpSHA256 and detached.file_digest.hex() == digest,
        "receipt does not match the signed checkpoint digest",
    )
    proofs = []
    for msg, attestation in detached.timestamp.all_attestations():
        if type(attestation) is BitcoinBlockHeaderAttestation:
            require(len(proofs) < MAX_ATTESTATIONS, "too many Bitcoin attestations")
            proofs.append((msg, attestation))
    require(proofs, "receipt has no Bitcoin attestation")
    return proofs


def verify(proofs, rpc):
    chain = rpc("getblockchaininfo")
    require(
        isinstance(chain, dict) and chain.get("chain") == "main"
        and chain.get("initialblockdownload") is False
        and type(chain.get("blocks")) is int and type(chain.get("headers")) is int
        and chain["blocks"] == chain["headers"],
        "Bitcoin RPC did not report a synced mainnet node",
    )
    checked = {}
    for msg, proof in proofs:
        height = proof.height
        if not 0 <= height <= chain["blocks"] - CONFIRMATIONS + 1:
            continue
        if height not in checked:
            block_id = rpc("getblockhash", height)
            require(isinstance(block_id, str) and re.fullmatch(r"[a-f0-9]{64}", block_id),
                    "Bitcoin RPC returned an invalid block hash")
            raw_header = rpc("getblockheader", block_id, False)
            require(isinstance(raw_header, str) and re.fullmatch(r"[a-f0-9]{160}", raw_header),
                    "Bitcoin RPC returned an invalid block header")
            header = CBlockHeader.deserialize(bytes.fromhex(raw_header))
            require(b2lx(header.GetHash()) == block_id, "Bitcoin header does not match its block hash")
            checked[height] = block_id, header
        block_id, header = checked[height]
        try:
            proof.verify_against_blockheader(msg, header)
        except VerificationError:
            continue
        require(rpc("getblockhash", height) == block_id, "Bitcoin chain changed during verification")
        return height
    raise ValueError("no matching Bitcoin attestation has six confirmations")


def main():
    try:
        _, digest, path = sys.argv
        with open(path, "rb") as receipt:
            proofs = attestations(digest, receipt)
        height = verify(proofs, Chainstack(os.environ.get("OLYMPUS_ARCHIVE_CHAINSTACK_HTTPS", "")))
    except Exception:
        # RPC errors may echo the credential-bearing URL. Do not log exceptions.
        sys.exit("Hosted Bitcoin verification failed: check receipt, confirmations and RPC configuration.")
    print(f"Verified timestamp against Chainstack Bitcoin mainnet at height {height}.")


if __name__ == "__main__":
    main()
