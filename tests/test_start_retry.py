"""util.run starts a program again when Windows could not start it, and only then."""
import sys
import unittest
from unittest import mock

from assetforge import util


def result(code, out="", err=""):
    return {"cmd": ["tool.exe"], "returncode": code, "stdout": out, "stderr": err, "timed_out": False}


class StartRetry(unittest.TestCase):
    def runs(self, *results):
        with mock.patch.object(util, "_run_once", side_effect=list(results)) as once, \
                mock.patch.object(util, "START_RETRY_DELAY", 0):
            done = util.run(["C:/bin/tool.exe", "x"])
        return done, once.call_count

    def test_a_program_that_did_not_start_is_started_again(self):
        done, calls = self.runs(result(util.START_FAILED), result(0, "ok"))
        self.assertEqual((done["returncode"], done["stdout"], calls), (0, "ok", 2))

    def test_two_failures_are_told_in_words(self):
        done, calls = self.runs(result(util.START_FAILED), result(util.START_FAILED))
        self.assertEqual(calls, 2)
        self.assertIn("could not start tool.exe", done["stderr"])

    def test_other_exit_codes_and_a_program_that_spoke_are_not_repeated(self):
        for first in (result(1), result(None), result(util.START_FAILED, "frame 1"), result(util.START_FAILED, "", "x")):
            self.assertEqual(self.runs(first), (first, 1))

    def test_the_real_exit_code_reads_as_that_number(self):
        if sys.platform != "win32":
            self.skipTest("a Windows exit code")
        with mock.patch.object(util, "START_RETRY_DELAY", 0):
            done = util.run([sys.executable, "-c", "import os; os._exit(-1073741502)"])
        self.assertEqual(done["returncode"], util.START_FAILED)
        self.assertIn("0xC0000142", done["stderr"])


if __name__ == "__main__":
    unittest.main()
