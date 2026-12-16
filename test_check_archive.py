# SPDX-License-Identifier: Apache-2.0
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

CHECKER = Path(__file__).resolve().with_name("check_archive.py")
PRIOR = "f" * 64
ROOT = "a" * 64


class CheckArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.env = dict(os.environ, OLYMPUS_ARCHIVE_START_PRIORS=json.dumps(
            {"demo": {"size": 0, "root": PRIOR}}
        ))
        self.verifier = self.path / "mock-verifier"
        self.verifier.write_text(
            '#!/bin/sh\nset -eu\n[ "$(cat "$2")" = synthetic ]\n'
            'if [ "$#" -eq 4 ]; then [ "$(cat "$4")" = "$3" ]; else [ "$#" -eq 2 ]; fi\n'
        )
        self.verifier.chmod(0o700)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Archive Test")
        self.git("config", "user.email", "archive@example.invalid")
        self.git("commit", "--allow-empty", "-qm", "bootstrap")
        self.base = self.git("rev-parse", "HEAD")
        (self.path / "checkpoints").mkdir()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.path, text=True).strip()

    def commit(self, seq=1, size="1", prior=PRIOR, root=ROOT,
               proof=b"synthetic", consistency=None):
        prefix = self.path / f"checkpoints/{seq:020}"
        prefix.with_suffix(".json").write_text(json.dumps(
            dict(shardId="demo", size=size, priorRoot=prior, snapshotRoot=root)
        ))
        prefix.with_suffix(".ots").write_bytes(proof)
        if consistency is not None:
            prefix.with_suffix(".consistency.json").write_bytes(consistency)
        self.git("add", "checkpoints")
        self.git("commit", "-qm", f"checkpoint {seq:020} {root}")
        return self.git("rev-parse", "HEAD")

    def verify(self, head, base=None):
        return subprocess.run(
            ["python3", str(CHECKER), base or self.base, head, "--verifier", str(self.verifier)],
            cwd=self.path, env=self.env, capture_output=True, text=True,
        ).returncode

    def test_accepts_exact_append(self):
        first = self.commit()
        second = self.commit(seq=2, size="2", prior=ROOT, root="b" * 64)
        self.assertEqual(self.verify(second, first), 0)

    def test_rejects_archive_sequence_gap(self):
        self.assertNotEqual(self.verify(self.commit(seq=2)), 0)

    def test_rejects_signed_position_repeat(self):
        first = self.commit()
        self.assertNotEqual(self.verify(self.commit(seq=2, size="1"), first), 0)

    def test_rejects_nonadjacent_signed_checkpoint(self):
        self.assertNotEqual(self.verify(self.commit(size="3")), 0)

    def test_verifies_gap_against_archived_pin_then_reuses_it_as_base(self):
        first = self.commit()
        gap = self.commit(seq=2, size="4", prior="c" * 64, root="b" * 64,
                          consistency=f"1:{ROOT}".encode())
        self.assertEqual(self.verify(gap, first), 0)
        third = self.commit(seq=3, size="5", prior="b" * 64, root="d" * 64)
        self.assertEqual(self.verify(third, gap), 0)
        self.assertEqual(self.verify(third), 0)

    def test_rejects_wrong_gap_anchor(self):
        wrong = self.commit(size="3", consistency=b"0:wrong")
        self.assertNotEqual(self.verify(wrong), 0)

    def test_rejects_unnecessary_proof(self):
        adjacent = self.commit(consistency=f"0:{PRIOR}".encode())
        self.assertNotEqual(self.verify(adjacent), 0)

    def test_rejects_modified_or_deleted_evidence(self):
        first = self.commit()
        self.git("rm", "checkpoints/00000000000000000001.ots")
        self.git("commit", "-qm", "remove proof")
        self.assertNotEqual(self.verify(self.git("rev-parse", "HEAD"), first), 0)

    def test_rejects_failed_verifier(self):
        self.assertNotEqual(self.verify(self.commit(proof=b"reject")), 0)

    def test_rejects_missing_verifier(self):
        head = self.commit()
        self.verifier.unlink()
        self.assertNotEqual(self.verify(head), 0)

    def test_rejects_missing_pin(self):
        head = self.commit()
        del self.env["OLYMPUS_ARCHIVE_START_PRIORS"]
        self.assertNotEqual(self.verify(head), 0)


if __name__ == "__main__":
    unittest.main()
