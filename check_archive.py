# SPDX-License-Identifier: Apache-2.0
"""Check new archive commits against an independently trusted base."""
import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

WIDTH = 20
CONSISTENCY = b"consistency.json"
PAIR = {b"json", b"ots"}
MAX_CONSISTENCY_BYTES = 8 * 1024
HASH = re.compile(r"[a-f0-9]{64}")
OID = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], timeout=60)


def object_bytes(oid, maximum):
    size = int(git("cat-file", "-s", oid))
    require(0 < size <= maximum, "archive object outside size limit")
    return git("cat-file", "blob", oid)


def tree_items(commit):
    files = {}
    for line in git("ls-tree", "-r", "-t", "-z", commit, "--", "checkpoints").split(b"\0"):
        if not line:
            continue
        meta, name = line.split(b"\t", 1)
        if name == b"checkpoints":
            require(meta.startswith(b"040000 tree "), "checkpoints must be a directory")
            continue
        match = re.fullmatch(rb"checkpoints/([0-9]{20})\.(json|ots|consistency\.json)", name)
        require(match and meta.startswith(b"100644 blob "), "invalid checkpoint path or mode")
        seq = int(match[1])
        files.setdefault(seq, {})[match[2]] = meta.split()[2].decode("ascii")
    for expected, (number, pair) in enumerate(sorted(files.items()), 1):
        require(number == expected and PAIR <= pair.keys(), "base archive has gaps or unpaired entries")
    return files


def unique_keys(pairs):
    result = {}
    for name, value in pairs:
        require(name not in result, "duplicate key in checkpoint JSON")
        result[name] = value
    return result


def position(entry):
    data = json.loads(entry.decode("utf-8"), object_pairs_hook=unique_keys)
    shard, size, prior, root = (data[k] for k in ("shardId", "size", "priorRoot", "snapshotRoot"))
    require(re.fullmatch(r"[A-Za-z0-9:._-]{1,128}", shard), "invalid shard")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", size) and int(size) < 2**64, "invalid checkpoint size")
    require(HASH.fullmatch(prior) and HASH.fullmatch(root), "invalid checkpoint roots")
    return shard, int(size), prior, root


def extend(prior_positions, entry, has_consistency):
    shard, size, prior, root = position(entry)
    require(shard in prior_positions, f"no trusted start position pinned for shard {shard}")
    prior_size, prior_root = prior_positions[shard]
    require(size > prior_size, f"checkpoint does not advance shard {shard}")
    if size == prior_size + 1:
        require(prior == prior_root, f"adjacent checkpoint has the wrong prior root for shard {shard}")
        require(not has_consistency, f"unexpected consistency proof for adjacent shard {shard}")
    else:
        require(has_consistency, f"checkpoint gap requires a consistency proof for shard {shard}")
    prior_positions[shard] = (size, root)
    return root, (f"{prior_size}:{prior_root}" if has_consistency else None)


def start_positions():
    configured = json.loads(os.environ["OLYMPUS_ARCHIVE_START_PRIORS"], object_pairs_hook=unique_keys)
    require(isinstance(configured, dict) and configured, "configure trusted shard start positions")
    pins = {}
    for shard, value in configured.items():
        size, root = value["size"], value["root"]
        require(type(size) is int and 0 <= size < 2**64 and HASH.fullmatch(root), "invalid archive start pin")
        pins[shard] = (size, root)
    return pins


def check(base, head, verifier):
    require(OID.fullmatch(base) and OID.fullmatch(head), "use exact commits, not revisions")
    require(base != head, "no checkpoint commit")
    require(verifier.is_absolute() and verifier.is_file() and os.access(verifier, os.X_OK),
            "trusted checkpoint signature and Bitcoin proof verifier is not installed")
    files = tree_items(base)
    positions = start_positions()
    for _, pair in sorted(files.items()):
        extend(positions, object_bytes(pair[b"json"], 512 * 1024), CONSISTENCY in pair)
    sequence = len(files)
    # Bound the submission and avoid processing a fork history.
    commits = git("rev-list", "--reverse", "--max-count=65", f"{base}..{head}").decode().splitlines()
    require(0 < len(commits) <= 64, "invalid submission length")
    parent = base
    for commit in commits:
        require(git("rev-list", "--parents", "-n", "1", commit).decode().split() == [commit, parent],
                "submission must extend the exact base with single-parent commits")
        sequence += 1
        stem = f"checkpoints/{sequence:0{WIDTH}d}"
        expected = {stem.encode() + b"." + ext for ext in PAIR}
        consistency_path = stem.encode() + b"." + CONSISTENCY
        pairs = git("diff-tree", "--no-commit-id", "--no-renames", "-r", "--raw", "-z", parent, commit).split(b"\0")
        require(len(pairs) in {5, 7}, "each commit must add a JSON/OTS pair and only the required gap proof")
        blobs = {}
        for metadata, path in zip(pairs[::2], pairs[1::2]):
            old_mode, new_mode, _, new_oid, status = metadata.split()
            require((path in expected or path == consistency_path) and old_mode == b":000000" and new_mode == b"100644" and status == b"A",
                    "only new files at the next sequence are allowed")
            blobs[path] = new_oid.decode("ascii")
        require(expected <= blobs.keys(), "missing JSON/OTS pair")
        checkpoint = object_bytes(blobs[f"{stem}.json".encode()], 512 * 1024)
        proof = object_bytes(blobs[f"{stem}.ots".encode()], 1024 * 1024)
        root, anchor = extend(positions, checkpoint, consistency_path in blobs)
        message = git("show", "-s", "--format=%B", commit).rstrip(b"\n")
        require(message == f"checkpoint {sequence:0{WIDTH}d} {root}".encode(), "invalid checkpoint commit message")
        with tempfile.TemporaryDirectory() as scratch:
            json_path = Path(scratch) / "entry.json"
            ots_path = Path(scratch) / "entry.ots"
            json_path.write_bytes(checkpoint)
            ots_path.write_bytes(proof)
            cmd = [str(verifier), str(json_path), str(ots_path)]
            if anchor is not None:
                sidecar_path = Path(scratch) / "entry.consistency.json"
                sidecar_path.write_bytes(object_bytes(blobs[consistency_path], MAX_CONSISTENCY_BYTES))
                cmd.extend([anchor, str(sidecar_path)])
            subprocess.run(cmd, check=True, timeout=180)
        parent = commit
    require(parent == head, "did not reach exact submitted head")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("base")
    cli.add_argument("head")
    cli.add_argument("--verifier", required=True, type=Path)
    args = cli.parse_args()
    try:
        check(args.base, args.head, args.verifier)
    except (KeyError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        cli.exit(1, f"archive rejected: {exc}\n")
