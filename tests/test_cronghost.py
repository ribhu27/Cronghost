import hashlib
import json
import shutil
import subprocess
import sys
import unittest
import uuid
from pathlib import Path


class CliTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd() / (".cronghost-test-" + uuid.uuid4().hex)
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)

    def cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, "-m", "cronghost", "--state", str(self.root),
                               *args], capture_output=True, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        return [json.loads(line) for line in proc.stdout.splitlines()]

    def job(self, script, *options, code=0):
        return self.cli("run", "--job", "backup", "--artifact", "backup.sql", *options,
                        "--", sys.executable, "-c", script, "{artifact}", code=code)

    def test_failed_output_preserves_published_backup_and_retry_history(self):
        write = "from pathlib import Path; import sys,os; p=Path(sys.argv[1]); "
        good, = self.job(write + "p.write_bytes(b'original')")
        bad, = self.job(write + "p.touch()", code=1)
        report, = self.cli("status", "--job", "backup")
        path = self.root / report["jobs"][0]["published_artifact"]
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), good["sha256"])
        self.assertEqual(bad["status"], "SILENT_FAILURE")
        self.assertEqual((self.root / bad["path"]).read_bytes(), b"")
        first, second = self.job(write + "p.write_bytes(b'' if os.environ['CRONGHOST_ATTEMPT']"
                                 "=='1' else b'recovered')", "--retries", "1")
        self.assertEqual(second["retry_of"], first["id"])
        report, = self.cli("status")
        self.assertEqual(report["jobs"][0]["current_run"], second["id"])
        self.assertEqual(len(report["runs"]), 4)
        self.assertEqual((self.root / second["path"]).read_bytes(), b"recovered")

    def test_missing_and_nonzero(self):
        missing, = self.job("pass", code=1)
        self.assertIsNone(missing["path"])
        self.assertEqual(missing["status"], "SILENT_FAILURE")
        failed, = self.job("import sys; sys.exit(7)", code=1)
        self.assertEqual(failed["exit_code"], 7)
        self.assertEqual(failed["status"], "FAILED")

    def test_demo_modes(self):
        for mode, reason in [("empty-output", "0 bytes"), ("partial-sync", "row_count"),
                             ("zombie-slowdown", "duration_ms"), ("garbage-template", "Invalid JSON")]:
            with self.subTest(mode=mode):
                runs = self.cli("demo", mode)
                bad, recovered = runs[-2:]
                self.assertEqual((bad["exit_code"], bad["status"]), (0, "SILENT_FAILURE"))
                self.assertIn(reason, " ".join(bad["reasons"]))
                self.assertEqual(recovered["retry_of"], bad["id"])
                self.assertEqual(recovered["status"], "GOOD")
