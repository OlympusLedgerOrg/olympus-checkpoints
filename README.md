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

**Publication is blocked until hosted verification is explicitly provisioned
and tested.** The hosted job uses a standard GitHub Linux runner. It builds
the Rust monitor verifier from a pinned Olympus source commit with the locked
dependencies. It verifies signatures with an independently obtained signer
public key, recomputes and matches `anchorHash`, then checks the committed
OpenTimestamps receipt against Chainstack's Bitcoin mainnet view. This trusts
Chainstack for the canonical chain; it is not independent Bitcoin full-node
validation. A timestamp alone does not establish a unique archive history.

The job runs only trusted-base code. It fetches candidate Git objects without
checking them out, and passes only the checkpoint, receipt and any required
consistency sidecar as data. The receipt parser uses the standard OpenTimestamps
library; the RPC client contacts only the configured Chainstack HTTPS host, with
no redirects, no calendar requests, and no upgrade or cached fallback. It
requires at least one matching Bitcoin attestation with six confirmations in
the provider's view. Pending receipts, wrong hashes, invalid signatures, and
unavailable verification fail closed.

For a size gap, the monitor verifier takes the previous accepted checkpoint's
size and root (or an independent starting pin) as its anchor and verifies the
candidate's `{prior_size, nodes, digest}` consistency sidecar against that
anchor. An adjacent checkpoint must have the matching signed prior root and no
sidecar. Archive sequence numbers cannot skip.

Keep publication disabled while you:
1. Obtain the 128-lowercase-hex signing public key out of band and store it
   as the repository variable `OLYMPUS_ARCHIVE_PQ_PUBLIC_KEY`. Set
   `OLYMPUS_ARCHIVE_START_PRIORS` to a JSON object mapping each allowed shard to
   `{"size": 0, "root": "<independently pinned prior root hex>"}`, using the
   actual preceding size. Do not source these pins from a candidate PR.
2. Decide whether to trust Chainstack. Create the separate `checkpoint-rpc`
   GitHub environment, restrict its deployment branch to protected `main`
   before adding credentials, then store the private HTTPS endpoint in the
   environment secret `OLYMPUS_ARCHIVE_CHAINSTACK_HTTPS`. Treat the entire URL
   as a credential. Never paste it into an issue, PR, code, or log. This
   environment must not have the status App private key.
3. In an isolated rehearsal, test a real confirmed checkpoint with the
   independently obtained signer pin and starting root. Also test a wrong key,
   pending and mismatched receipts, and missing RPC configuration. Keep the
   required status check in place. If you require an independently operated
   Bitcoin node rather than Chainstack, do not opt into this hosted mode.

For a local Linux rehearsal, put the pinned `olympus-verifier` on PATH, activate
a Python virtual environment containing the hashed wheels in
`trusted/requirements-hosted.txt`, and supply the two pins and HTTPS endpoint
through the environment. In the same checkout, verify the exact trusted base
and candidate Git objects:

```sh
python3 check_archive.py <exact-trusted-base-sha> <exact-candidate-sha> --verifier "$PWD/trusted/verify-entry"
```

Before activation, restrict the `checkpoint-status` environment to the
protected `main` branch. Install a private GitHub App on this repository only,
with **Commit statuses: Read and write**, no contents access, and no webhooks.
Set `CHECKPOINT_STATUS_APP_CLIENT_ID` as an environment variable in
`checkpoint-status` and store the app's PEM as the **environment secret**
`CHECKPOINT_STATUS_APP_PRIVATE_KEY`. Do not put the PEM in a repository-wide
secret, in the publisher, or in Git. The trusted workflow mints a short-lived
token scoped to this repository and commit statuses. Select that app as the
only accepted source of `checkpoint-archive-integrity`; candidate workflows
must not be able to report that status. After the hosted policy is reviewed, the pins and credentials are provisioned,
and the rehearsal passes, set the repository variables
`OLYMPUS_ARCHIVE_BITCOIN_SOURCE=chainstack` and
`OLYMPUS_ARCHIVE_VERIFICATION_READY=true`. Both must be set for validation to run.
Do not weaken the required check to land a policy change; use the archive's
separate governance process.

Prohibit deletion and force-pushes on main, require up-to-date PRs, and require
`checkpoint-archive-integrity` from that app with no publisher bypass. Do not execute code from the candidate:
the validator reads its Git objects as data. Governance changes to trusted
policy require a separate authorized process. Verify the rule on a disposable
submission before admitting any entries.

## Export Bitcoin header observations for desktop Olympus

After the policy-only workflow has been independently reviewed and merged into
protected main, run **Export public Bitcoin header observations** manually from
the Actions tab on main. Supply the confirmed Bitcoin block height(s) needed
by your OpenTimestamps receipt (for one block, use the same first and last
height). A run is limited to 100 consecutive headers and at least six
confirmations reported by both Chainstack and Blockstream.

The workflow uses the existing `checkpoint-rpc` environment secret, and only
the exporter source from the exact reviewed Olympus commit
`2b6be6b7fc1a11587bc8f2cdb964cf02b95a82d9`. There are no writes to Git,
checkpoint history, or archive status. The credential is passed only to the
exporter step; no RPC credential, document hash, or source file goes into the
artifact. Download `bitcoin-provider-headers` from the successful run. It
contains only `headers.json` and `headers.json.provenance.json` (public block
data, including the observation time and exact manifest digest). It expires
after one day.

The pair reports operator-observed hosted provider agreement, **not**
independent full-node validation, proof verification, or archive admission.
Recheck the manifest digest, requested heights, and provenance before loading
both files into a node that supports the provider-pair source mode. Do not
load this as a trusted Bitcoin Core export or upgrade a receipt just because
the artifact exists. Do not enable or run this workflow before the required
policy review; no archive-integrity gate or environment restriction is
changed by this workflow. If it fails, inspect the run's generic failure
reason and correct the configuration or retry; there is no single-provider
fallback. Rollback is a separately reviewed removal of this manual workflow;
existing archive entries and their verifier remain untouched.

## Archive-policy changes

The automatic integrity validator accepts checkpoint appends only. It cannot
approve verifier, workflow, trust-source, or other policy changes. Treat those
as a separate maintainer decision, not as an exception for a checkpoint
submission:

1. Open a policy-only PR. Do not include checkpoint files or combine a policy
   change with archive publication. Record the exact base and head, the policy
   paths changed, and the trust decision. Require archive tests and CodeQL to
   pass on the reviewed head. When changing verification, also record a
   no-publication rehearsal on real evidence, including refusal tests.
2. The repository owner (or a separately designated maintainer who did not
   prepare the change) reviews the exact diff and records explicit approval
   on the PR. Review what runs with each credential, confirm the trusted
   source and candidate-data separation, and record rollback steps. Any
   change to the reviewed head or base invalidates approval.
3. For this bootstrap only, the owner must separately authorize an
   independently controlled policy verdict from the existing Integrity App.
   It must identify the reviewed base and head, link the review record, and
   visibly say **policy change approved; no checkpoint verified**.
   Only post it to the reviewed policy-only head after confirming that the
   head and base are unchanged and the applicable checks remain green. Never
   make a candidate-controlled workflow or the publisher able to post that
   verdict. Do not disable the required status, change its App source, or
   grant a bypass. If no authorized independent App path exists, keep the PR
   blocked rather than minting a success verdict. Future policy changes need
   their own reviewed governance path, not a reusable bootstrap exemption.
4. The owner merges only the approved policy revision. Keep publication
   disabled while provisioning the reviewed configuration. For a rollback,
   stop publication first and revert the policy in a separately reviewed
   change; never edit or remove published checkpoint evidence. Rebase any
   pending checkpoint PR onto the new main and require the automatic
   Integrity App verdict on its exact new head before merging.

Independent readers should retain and compare previously observed main Git
heads or maintain mirrors. A timestamp proves when a commitment existed; it
does not establish a unique history. Compare signed statements for the same
signer, shard and size, and verify consistency proofs across sizes. A GitHub
owner can change repository settings, so branch protection cannot replace
independent comparison.

Apache-2.0, matching the main Olympus repository.
