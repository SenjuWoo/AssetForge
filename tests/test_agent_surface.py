"""The 0.21.0 agent surface: brief, recipe search, detached jobs, and the MCP
server's two protocol eras. Everything here runs the real CLI (and, for MCP,
the real stdio server) in a temporary project."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import ROOT, make_png, run_cli  # noqa: E402


def _dead_pid() -> int:
    pid = 29999
    while True:
        try:
            os.kill(pid, 0)
        except OSError:
            return pid
        pid += 1


class BriefTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="af-brief-"))
        # Each test made a project in TEMP and never removed it (26 left behind by 0.24.0's gates).
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.assertEqual(run_cli(["init", "."], cwd=self.dir).returncode, 0)

    def test_brief_is_small_and_names_every_recipe(self):
        result = run_cli(["brief", "--json"], cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertLess(len(result.stdout), 20_000, "brief must stay a cold-start paragraph, not a dump")
        self.assertEqual(payload["state"], "READY")
        self.assertEqual(payload["project"], str(self.dir.resolve()))
        ids = {row["id"] for row in payload["recipes"]}
        self.assertIn("mesh-gameready", ids)
        self.assertIn("image-prep", ids)
        self.assertTrue(all(row["ready"] for row in payload["recipes"] if row["id"] == "image-prep"))
        self.assertIn("status", payload["commands"])
        self.assertIn("cancel", payload["commands"])
        self.assertEqual(payload["exit_codes"]["5"], "validation or budget failed")

    def test_recipes_search_and_compact(self):
        result = run_cli(["recipes", "--search", "game ready", "--compact", "--json"], cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        rows = json.loads(result.stdout)
        ids = {row["id"] for row in rows}
        self.assertIn("mesh-gameready", ids)
        self.assertIn("params", rows[0])
        none = run_cli(["recipes", "--search", "no-such-thing-xyz", "--compact", "--json"], cwd=self.dir)
        self.assertEqual(json.loads(none.stdout), [])


class DetachedJobTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="af-jobs-"))
        self.addCleanup(shutil.rmtree, self.dir, True)  # runs after a test's own cleanups (a child is killed first)
        self.assertEqual(run_cli(["init", "."], cwd=self.dir).returncode, 0)
        make_png(self.dir / "pic.png")

    def test_detached_run_lifecycle(self):
        started = run_cli(["run", "image-prep", "--input", "pic.png", "--detach", "--json"], cwd=self.dir)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        job = json.loads(started.stdout)["job"]
        self.assertTrue(job["detached"])
        self.assertIn(job["status"], ("QUEUED", "RUNNING", "SUCCEEDED"))
        waited = run_cli(["status", job["id"], "--wait", "60", "--summary"], cwd=self.dir)
        self.assertEqual(waited.returncode, 0, waited.stdout + waited.stderr)
        view = json.loads(waited.stdout)
        self.assertEqual(view["status"], "SUCCEEDED")
        self.assertTrue(view["done"])
        self.assertEqual(view["exit_code"], 0)
        self.assertIsNotNone(view["asset"])
        self.assertTrue(any(step["name"] == "image.convert" for step in view["steps"]))
        # The worker's own answer is kept in the job folder.
        result_file = self.dir / ".assetforge" / "jobs" / job["id"] / "result.json"
        self.assertTrue(result_file.is_file())
        self.assertEqual(json.loads(result_file.read_text(encoding="utf-8"))["summary"]["status"], "SUCCEEDED")
        listing = run_cli(["jobs", "--json"], cwd=self.dir)
        self.assertEqual(json.loads(listing.stdout)["active"], 0)

    def test_detach_preflight_never_queues_a_bad_run(self):
        result = run_cli(["run", "mesh-gameready", "--input", "missing.glb", "--detach", "--json"], cwd=self.dir)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        listing = run_cli(["jobs", "--json"], cwd=self.dir)
        self.assertEqual(json.loads(listing.stdout)["jobs"], [])

    def test_cancel_stops_a_running_worker(self):
        # A finished detached job's record, rewritten as RUNNING on this host
        # with a child process's pid, is exactly the shape a live worker
        # presents to `cancel` (whose kill must reach the child's tree, never
        # a pid we merely hope is the worker's).
        started = run_cli(["run", "image-prep", "--input", "pic.png", "--detach", "--json"], cwd=self.dir)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        job_id = json.loads(started.stdout)["job"]["id"]
        done = run_cli(["status", job_id, "--wait", "60"], cwd=self.dir)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        folder = self.dir / ".assetforge" / "jobs" / job_id
        record = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        # Its own session, so it leads its own process group like a real
        # detached worker; in the test runner's group, `cancel`'s group kill
        # would take the suite with it (it did, on Linux CI).
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        record.update(status="RUNNING", pid=child.pid, host=socket.gethostname(),
                      finished=None, exit_code=None, current="image.convert")
        (folder / "job.json").write_text(json.dumps(record), encoding="utf-8")
        cancelled = run_cli(["cancel", job_id, "--json"], cwd=self.dir)
        self.assertEqual(cancelled.returncode, 0, cancelled.stdout + cancelled.stderr)
        child.wait(timeout=30)
        self.assertNotEqual(child.returncode, 0)
        after = run_cli(["status", job_id, "--json"], cwd=self.dir)
        self.assertEqual(json.loads(after.stdout)["status"], "CANCELLED")

    def test_wait_holds_a_finished_job_until_its_worker_records_the_exit_code(self):
        # The runner saves SUCCEEDED, then the worker's CLI saves its exit code
        # (5 when a check failed). `status --wait` landing between the two once
        # answered exit 0 with exit_code None (Windows CI, 3.15).
        folder = self.dir / ".assetforge" / "jobs" / "20990101T000000-late01"
        folder.mkdir(parents=True)
        record = {
            "schema": 1, "id": "20990101T000000-late01", "recipe": "image-prep", "status": "SUCCEEDED",
            "started": "2099-01-01T00:00:00+00:00", "finished": "2099-01-01T00:00:01+00:00", "params": {},
            "asset": None, "sources": {}, "steps": [], "error": None, "pid": None, "host": socket.gethostname(),
            "detached": True, "command": None, "current": None, "exit_code": None, "created_ns": 1,
        }
        writer = ("import json, sys, time; p = sys.argv[1]; time.sleep(1.5); d = json.load(open(p, encoding='utf-8'));"
                  "d['exit_code'] = 5; open(p, 'w', encoding='utf-8').write(json.dumps(d)); time.sleep(0.5)")
        job_file = folder / "job.json"
        child = subprocess.Popen([sys.executable, "-c", writer, str(job_file)], start_new_session=True)
        self.addCleanup(lambda: child.poll() is None and child.kill())
        record["pid"] = child.pid
        job_file.write_text(json.dumps(record), encoding="utf-8")
        waited = run_cli(["status", "20990101T000000-late01", "--wait", "30", "--summary"], cwd=self.dir)
        self.assertEqual(waited.returncode, 5, waited.stdout + waited.stderr)
        self.assertEqual(json.loads(waited.stdout)["exit_code"], 5)
        child.wait(timeout=30)

    def test_dead_worker_is_reconciled_failed(self):
        folder = self.dir / ".assetforge" / "jobs" / "20990101T000000-dead01"
        folder.mkdir(parents=True)
        (folder / "job.json").write_text(json.dumps({
            "schema": 1, "id": "20990101T000000-dead01", "recipe": "image-prep", "status": "RUNNING",
            "started": "2099-01-01T00:00:00+00:00", "finished": None, "params": {}, "asset": None,
            "sources": {}, "steps": [{"name": "image.inspect", "status": "START", "detail": ""}],
            "error": None, "pid": _dead_pid(), "host": socket.gethostname(), "detached": True,
            "command": None, "current": "image.inspect", "exit_code": None, "created_ns": 1,
        }), encoding="utf-8")
        record = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "RUNNING")
        status = run_cli(["status", "20990101T000000-dead01", "--json"], cwd=self.dir)
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        view = json.loads(status.stdout)
        self.assertEqual(view["status"], "FAILED")
        self.assertIn("without finishing", view["error"])
        self.assertIsNone(view["current"])


class McpProtocolTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="af-mcp-"))
        self.addCleanup(shutil.rmtree, self.dir, True)  # runs after a test's own cleanups (a child is killed first)
        self.assertEqual(run_cli(["init", "."], cwd=self.dir).returncode, 0)
        make_png(self.dir / "pic.png")

    def _serve(self, messages) -> dict:
        feed = "".join(json.dumps(m) + "\n" for m in messages)
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        proc = subprocess.run([sys.executable, "-m", "assetforge", "mcp"], input=feed, capture_output=True,
                              text=True, encoding="utf-8", timeout=300, cwd=self.dir, env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return {m["id"]: m for m in map(json.loads, proc.stdout.splitlines()) if "id" in m}

    def test_modern_discover_and_typed_tools(self):
        meta = {"_meta": {"protocolVersion": "2026-07-28"}}
        replies = self._serve([
            {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": meta},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {**meta, "name": "assetforge_brief", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                **meta, "name": "assetforge_run_recipe",
                "arguments": {"recipe": "image-prep", "inputs": "pic.png", "wait_s": 30}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"_meta": {"protocolVersion": "2099-01-01"}, "name": "assetforge_brief", "arguments": {}}},
        ])
        discover = replies[1]["result"]
        self.assertEqual(discover["resultType"], "complete")
        self.assertIn("2026-07-28", discover["supportedVersions"])
        self.assertEqual(discover["serverInfo"]["name"], "assetforge")
        brief = replies[2]["result"]["structuredContent"]
        self.assertTrue(brief["ok"], brief)
        self.assertEqual(brief["data"]["project"], str(self.dir.resolve()))
        ran = replies[3]["result"]["structuredContent"]
        self.assertTrue(ran["ok"], ran)
        self.assertEqual(ran["job"]["status"], "SUCCEEDED")
        self.assertEqual(ran["job"]["exit_code"], 0)
        self.assertEqual(replies[4]["error"]["code"], -32022)

    def test_legacy_initialize_and_unknown_method(self):
        replies = self._serve([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "server/discover", "params": {}},
        ])
        self.assertEqual(replies[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertNotIn("resultType", replies[1]["result"])
        names = [tool["name"] for tool in replies[2]["result"]["tools"]]
        self.assertIn("assetforge_run_recipe", names)
        self.assertEqual(replies[3]["error"]["code"], -32601)

    def test_print_config_names_both_entry_points(self):
        result = run_cli(["mcp", "--print-config"], cwd=self.dir)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("mcpServers", result.stdout)
        self.assertIn("forge_mcp.py", result.stdout)
        self.assertIn("[mcp_servers.assetforge]", result.stdout)
        entry = json.loads(result.stdout.split("\n\n#", 1)[0])["mcpServers"]["assetforge"]
        # A stdio host spawns the command without a shell: Windows .cmd shims and
        # POSIX shell wrappers cannot be that command, so the snippet names the
        # interpreter that is running assetforge.
        if os.name == "nt":
            self.assertEqual(entry["command"], sys.executable)
        self.assertEqual(entry["args"][-1], "mcp")


if __name__ == "__main__":
    unittest.main()
