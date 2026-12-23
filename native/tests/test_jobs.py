import os
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from termux_mcp import jobs, mcp_core


class JobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.registry = patch.multiple(jobs, JOBS={}, REQUESTS={})
        self.registry.start()
        self.addCleanup(self.registry.stop)

    def launch(self, command, **kw):
        p = {"request_id": uuid.uuid4().hex, "command": command, "cwd": str(self.root)}
        p.update(kw)
        return jobs.run("job_start", p), p

    def wait(self, jid):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            sc = jobs.run("job_poll", {"job_id": jid})["structuredContent"]
            if sc["status"] != "running":
                return sc
            time.sleep(.025)
        self.fail("Job did not reach a terminal state")

    def test_exit_and_output(self):
        out, _ = self.launch("printf 'first'; sleep 0.1; printf ' last'; exit 0")
        state = self.wait(out["structuredContent"]["job_id"])
        self.assertEqual((state["status"], state["returncode"], state["output"]), ("done", 0, "first last"))

    def test_failed_even_with_success_text(self):
        out, _ = self.launch("printf 'Completed'; exit 7")
        state = self.wait(out["structuredContent"]["job_id"])
        self.assertEqual((state["status"], state["returncode"]), ("failed", 7))

    def test_no_replay_and_reopen(self):
        out, p = self.launch("printf 'x' >> count.txt")
        jid = out["structuredContent"]["job_id"]
        self.wait(jid)
        self.assertEqual(jobs.run("job_start", p)["structuredContent"]["job_id"], jid)
        self.assertEqual(jobs.run("job_open", {"job_id": jid})["structuredContent"]["status"], "done")
        self.assertEqual((self.root / "count.txt").read_text(), "x")
        self.assertTrue(jobs.run("job_start", dict(p, command="printf 'different'"))["is_error"])
        self.assertEqual(len(jobs.run("job_list", {})["structuredContent"]["jobs"]), 1)

    def test_bounded_output(self):
        out, _ = self.launch("python -c 'print(\"x\"*60000); print(\"tail\")'")
        state = self.wait(out["structuredContent"]["job_id"])
        self.assertEqual(state["status"], "done")
        self.assertTrue(state["output_truncated"])
        self.assertLessEqual(len(state["output"].encode()), jobs.OUTPUT_LIMIT)
        self.assertTrue(state["output"].endswith("tail\n"))

    def test_security_and_filter(self):
        for command in ("sudo id", "vim sample", "reboot"):
            with patch.object(jobs.subprocess, "Popen") as spawn:
                out, _ = self.launch(command)
                self.assertTrue(out["is_error"])
                spawn.assert_not_called()
        with patch.object(jobs.mcp_config, "tools_filter", return_value=([], ["run"])):
            out, _ = self.launch("printf 'fixture'")
            self.assertTrue(out["is_error"])

    def test_remote_transport_and_unknown_exit(self):
        cfg = {"host": "fixture.invalid", "user": "fixture", "require_tty": True}
        import subprocess
        real = subprocess.Popen
        with patch.object(jobs.ssh_tools, "_profile", return_value=cfg):
            with patch.object(jobs.subprocess, "Popen", side_effect=lambda **kw: real(
                ["sh", "-c", "printf 'connection lost'; exit 255"], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)) as spawn:
                p = {"request_id": uuid.uuid4().hex, "command": "printf test", "profile": "fixture"}
                out = jobs.run("job_start", p)
                jid = out["structuredContent"]["job_id"]
                args = spawn.call_args.kwargs["args"]
                self.assertIn("-T", args)
                self.assertNotIn("-tt", args)
                self.assertIn("StrictHostKeyChecking=yes", args)
                self.assertEqual(self.wait(jid)["status"], "unknown")

    def test_detached_output_does_not_hang(self):
        out, _ = self.launch("sleep 3 & printf 'foreground exited'")
        state = self.wait(out["structuredContent"]["job_id"])
        self.assertIn(state["status"], ("unknown", "done"))
        if state["status"] == "unknown":
            self.assertIn("detached", state["detail"])

    def test_dispatch_registry(self):
        defs = {t["name"]:t for t in mcp_core.tool_list()["tools"]}
        self.assertEqual(len(defs), 104)
        self.assertEqual(defs["job_start"]["_meta"]["ui"]["resourceUri"], jobs.URI)
        session = mcp_core.MCPSession("jobs-fixture", "stdio")
        result = mcp_core.dispatch(session, "tools/call", {"name":"job_start", "arguments":{
            "command":"printf 'fixture'", "request_id":uuid.uuid4().hex, "cwd":str(self.root)}})
        jid = result["structuredContent"]["job_id"]
        self.assertEqual(self.wait(jid)["status"], "done")
        self.assertIn(jobs.URI, [x["uri"] for x in mcp_core.dispatch(session,"resources/list",{})["resources"]])
