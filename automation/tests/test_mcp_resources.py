import os
import subprocess
import tempfile
import unittest
from pathlib import Path


class McpResourceTests(unittest.TestCase):
    def test_only_mcp_files_are_collected_and_dependency_junction_is_rejected(self):
        from automation.mcp_resources import collect_mcp_resources
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mcp = root / "automation/mcp"
            server = mcp / "node_modules/ygocdb-mcp-server/dist/index.js"
            server.parent.mkdir(parents=True)
            server.write_text("server", encoding="utf-8")
            (mcp / "worker.mjs").write_text("worker", encoding="utf-8")
            (mcp / "package.json").write_text("{}", encoding="utf-8")
            outside = root / "private"; outside.mkdir()
            (outside / "secret.txt").write_text("must not ship", encoding="utf-8")
            data = collect_mcp_resources(root)
            self.assertIn((str(server), "automation/mcp/node_modules/ygocdb-mcp-server/dist"), data)
            self.assertFalse(any("secret" in source for source, _ in data))
            link = mcp / "node_modules/unexpected-link"
            if os.name == "nt":
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside)],
                               check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                link.symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "link|junction"):
                collect_mcp_resources(root)
