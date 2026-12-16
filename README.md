# Olympus checkpoint archive

This archive is intended to hold an append-only public record of signed
[Olympus](https://github.com/OlympusLedgerOrg/Olympus) checkpoints and their
Bitcoin-backed OpenTimestamps receipts. Archive history is never rewritten.

After the initial policy commit, each entry adds
`checkpoints/00000000000000000001.json` and
`checkpoints/00000000000000000001.ots`, incrementing this 20-digit archive sequence
by one with each entry. A nonadjacent shard size also requires
a same-sequence `.consistency.json` proof; an adjacent entry contains only the pair.
Choose the first pinned signed checkpoint deliberately; archive sequence 1
is the start of this publication log, not a claim of shard genesis or
complete historical coverage. The archive sequence is separate from any shard
size. Keep each shard and signer identity distinct.
The commit subject is `checkpoint <padded-sequence> <snapshot-root>`. JSON
contains the unmodified checkpoint item from the monitor response; it is not
an Olympus checkpoint bundle. The proof timestamps the checkpoint's
recomputed anchor digest, **not** a hash of the JSON file.

## Verification and activation

**Scaffold only. Publication is intentionally blocked until the trusted runner
and signer pin are provisioned.** The supplied `trusted/verify-entry` command
runs from trusted-base code and accepts the JSON and detached OTS filenames. It must
verify the monitored checkpoint using the Olympus offline Rust
`checkpoint_v6::verify_checkpoint` implementation with an independently
obtained signer public key; recompute and match `anchorHash`; and verify the
detached timestamp against that digest and independent Bitcoin chain data.
Pending timestamps, signature errors, unpinned keys and unavailable verification
must be hard failures. Verify the timestamp without contacting a calendar: use
a parser and independently supplied Bitcoin data, or isolate the verification
process with network egress restricted to the independently operated Bitcoin
node. Do not run a stock client that may auto-upgrade from a candidate-specified
calendar with open network access or credentials. Use the dedicated Olympus
monitor verifier (not the bundle verifier):

```sh
olympus-verifier verify-monitor-checkpoint --entry entry.json --pq-public-key "$PIN"
```

For a gap, append `--anchor "<previous-size>:<previous-root>" --consistency-proof entry.consistency.json`.
Use the previous accepted checkpoint for that shard, or your independent
starting pin. The sidecar carries the Olympus proof envelope
`{prior_size, nodes, digest}` from `GET /monitor/checkpoints/consistency`;
it never supplies the trusted root. Verification must fold from the pinned
root to the signed target root. Archive sequence numbers still cannot skip.

`PIN` is 128 lowercase hex characters for the independently sourced public
key. On success the adapter emits the recomputed 64-character anchor digest;
use that digest (never a candidate-controlled digest) as the precomputed
digest for OTS verification. For a detached proof, a stock verifier invocation
is `ots --no-default-whitelist --no-cache verify -d "$DIGEST" entry.ots` only inside the restricted environment
described above with the trusted Bitcoin Core node configured. Ensure the
check really requires a successful confirmed Bitcoin attestation, not merely
a readable receipt.

Keep publication disabled until you have:
1. An authenticated, out-of-band copy of the node's checkpoint SLH-DSA
   signing public key (not the key served by the candidate). Store and review
   the signing pin as the repository variable `OLYMPUS_ARCHIVE_PQ_PUBLIC_KEY`.
   Set `OLYMPUS_ARCHIVE_START_PRIORS` to a JSON object mapping each allowed
   shard to `{"size": 0, "root": "<independently pinned prior root hex>"}`.
   Use the actual preceding size, not necessarily zero. Preserve these starting
   pins. For an adjacent checkpoint require a matching signed prior root;
   for a gap require the verified sidecar. A missing or invalid proof rejects
   the entry.
2. A verification environment with independently synchronized Bitcoin chain
   data, e.g. a dedicated, isolated, ephemeral Linux runner labeled
   `checkpoint-verification`, with read-only access to headers
   from a separately synced Bitcoin Core node. Hosted CI cannot assume a
   trusted node is present. The runner must not fall back to proof-supplied
   calendars or loose headers from the checkpoint operator.
3. Install the pinned Olympus monitor-verifier binary and pinned OpenTimestamps
   client on the runner, from verified releases or trusted source revisions.
   The bundled wrapper recomputes the signed checkpoint digest before
   verifying the finished timestamp against the independent chain. Only the JSON, OTS, and required consistency
   sidecar are passed as data to the trusted verifier. Test acceptance of a real confirmed proof and
   rejection of pending, mismatched, and missing-input proofs before launch.

To validate locally after provisioning, use
`python3 check_archive.py <exact-trusted-base-sha> <exact-candidate-sha> --verifier /absolute/path/to/verify-entry`.

Before activation, restrict the `checkpoint-status` environment to the
protected `main` branch. Install a private GitHub App on this repository only,
with **Commit statuses: Read and write**, no contents access, and no webhooks.
Set `CHECKPOINT_STATUS_APP_CLIENT_ID` as an environment variable in
`checkpoint-status` and store the app's PEM as the **environment secret**
`CHECKPOINT_STATUS_APP_PRIVATE_KEY`. Do not put the PEM in a repository-wide
secret, in the publisher, or in Git. The trusted workflow mints a short-lived
token scoped to this repository and commit statuses. Select that app as the
only accepted source of `checkpoint-archive-integrity`; candidate workflows
must not be able to report that status. Set `OLYMPUS_ARCHIVE_VERIFICATION_READY=true`
only after the runner and pins are provisioned.

Prohibit deletion and force-pushes on main, require up-to-date PRs, and require
`checkpoint-archive-integrity` from that app with no publisher bypass. Do not execute code from the candidate:
the validator reads its Git objects as data. Governance changes to trusted
policy require a separate authorized process. Verify the rule on a disposable
submission before admitting any entries.

Independent readers should retain and compare previously observed main Git
heads or maintain mirrors. A timestamp proves when a commitment existed; it
does not establish a unique history. Compare signed statements for the same
signer, shard and size, and verify consistency proofs across sizes. A GitHub
owner can change repository settings, so branch protection cannot replace
independent comparison.

Apache-2.0, matching the main Olympus repository.
