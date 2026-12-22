import os
import sys
from tempfile import TemporaryDirectory
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.vla_runs.tool_cache import cache_path, cache_environment, default_root, run_tool
from tools.vla_runs.frontend import run_frontend, prepare_frontend

HERE = Path(__file__).resolve().parent
SAMPLE = HERE / "fixture"


class ToolCacheTests(unittest.TestCase):
    def test_per_tool_and_platform_namespace(self):
        self.assertEqual(cache_path(SAMPLE, "uv", "Linux", "x86_64"), SAMPLE / "linux-x86_64" / "uv")
        self.assertEqual(cache_path(SAMPLE, "npm", "Windows", "AMD64"), SAMPLE / "windows-amd64" / "npm")

    def test_default_paths_respect_platform_conventions(self):
        self.assertEqual(default_root({"LOCALAPPDATA": str(SAMPLE)}, "Windows"), SAMPLE / "VietLawAssist" / "tool-cache")
        self.assertEqual(default_root({"XDG_CACHE_HOME": str(SAMPLE)}, "Linux"), SAMPLE / "vietlawassist" / "tool-cache")

    def test_process_scope_and_offline(self):
        original = {"npm_config_cache": "original", "UV_CACHE_DIR": "existing", "PATH": "x"}
        npm = cache_environment("npm", SAMPLE, original, offline=True)
        uv = cache_environment("uv", SAMPLE, original, offline=True)
        self.assertEqual(original["npm_config_cache"], "original")
        self.assertEqual(original["UV_CACHE_DIR"], "existing")
        self.assertNotIn("npm_config_cache", npm)
        self.assertEqual(npm["NPM_CONFIG_CACHE"], str(SAMPLE))
        self.assertEqual(npm["NPM_CONFIG_OFFLINE"], "true")
        self.assertEqual(uv["UV_CACHE_DIR"], str(SAMPLE))
        self.assertEqual(uv["UV_LINK_MODE"], "copy")
        self.assertEqual(uv["UV_OFFLINE"], "1")

    def test_explicit_cache_argument_is_rejected(self):
        for option in ("--cache", "--cache=/elsewhere", "--cache-dir=/elsewhere"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                run_tool("uv", [option], SAMPLE)

    @patch("tools.vla_runs.tool_cache.subprocess.run")
    @patch("tools.vla_runs.tool_cache.executable", return_value=[sys.executable])
    @patch("tools.vla_runs.tool_cache.cache_path", return_value=SAMPLE / "windows-amd64" / "npm")
    def test_child_receives_exact_arguments_cache_path_and_cwd(self, choose_cache, find, run):
        run.return_value.returncode = 7
        args = ["tool action", 'an argument with "quotes"', "literal&mark"]
        self.assertEqual(run_tool("npm", args, SAMPLE, cwd=HERE, offline=True).returncode, 7)
        self.assertEqual(run.call_args.args[0], [sys.executable, *args])
        self.assertEqual(run.call_args.kwargs["cwd"], HERE)
        self.assertEqual(run.call_args.kwargs["env"]["NPM_CONFIG_CACHE"], str(SAMPLE / "windows-amd64" / "npm"))
        self.assertNotIn("shell", run.call_args.kwargs)


class FrontendTests(unittest.TestCase):
    def test_existing_installation_cannot_be_cleaned_by_npm_ci(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            for name in ("package.json", "package-lock.json"):
                (p / name).write_text("{}")
            (p / "node_modules").mkdir()
            with self.assertRaises(FileExistsError):
                prepare_frontend(p, p / "logs")

    @patch("tools.vla_runs.frontend.run_tool")
    @patch("tools.vla_runs.frontend.prepare_frontend")
    def test_offline_install_tests_types_build_and_distinct_logs(self, prepare, tool):
        prepare.return_value = (SAMPLE, SAMPLE / "logs")
        tool.return_value.returncode = 0
        with patch("tools.vla_runs.frontend.open_log") as evidence:
            self.assertEqual(run_frontend(SAMPLE, SAMPLE / "logs", HERE / "shared"), 0)
        commands = [c.args[1] for c in tool.call_args_list]
        self.assertEqual(commands, [
            ["ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund"],
            ["test"], ["run", "typecheck"], ["run", "build"],
        ])
        self.assertEqual([c.args[0].name for c in evidence.call_args_list], [
            "npm.log", "frontend.log", "typecheck.log", "build.log"
        ])
        for call in tool.call_args_list:
            self.assertEqual(call.args[2], HERE / "shared")
            self.assertEqual(call.kwargs["cwd"], SAMPLE)
            self.assertTrue(call.kwargs["offline"])

    @patch("tools.vla_runs.frontend.run_tool")
    @patch("tools.vla_runs.frontend.prepare_frontend")
    def test_failed_install_keeps_log_and_prevents_build(self, prepare, tool):
        prepare.return_value = (SAMPLE, SAMPLE / "logs")
        tool.return_value.returncode = 17
        with patch("tools.vla_runs.frontend.open_log") as evidence:
            self.assertEqual(run_frontend(SAMPLE, SAMPLE / "logs", HERE / "shared"), 17)
        self.assertEqual(tool.call_count, 1)
        self.assertEqual(evidence.call_args.args[0].name, "npm.log")


if __name__ == "__main__":
    unittest.main()
