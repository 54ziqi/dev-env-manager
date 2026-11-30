# -*- coding: utf-8 -*-
"""Neo4j 支持相关回归测试（业务层，纯本地、不联网、不启动真实服务）。

覆盖：
- app.deps：Neo4j 版本 → 官方 JDK 要求、依赖校验、JAVA_HOME 注入；
- app.providers：版本表 / 官方 URL / 命令分代 / 自定义下载源；
- app.neo4jsvc：实例隔离、配置键按版本分支、密码与建库逻辑、
  以及「重置密码必须还原认证配置」这条安全红线。

运行：python -m unittest tests.test_neo4j -v
"""

import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import deps, neo4jsvc  # noqa: E402
import app.downloader as downloader  # noqa: E402
import app.neo4jsvc as svc  # noqa: E402
from app.downloader import set_proxy  # noqa: E402
from app.config import Box  # noqa: E402
from app.providers import PROVIDERS, TOOL_ORDER, apply_custom_download_base  # noqa: E402
from app.ui.constants import guess_version_from_name  # noqa: E402


class Neo4jTestCase(unittest.TestCase):
    """构造一个带 Java 21 与 Neo4j 5.26.33 的临时 Box。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_neo4j_"))
        self.box = Box(self.tmp / "box.json")

        self.jdk = self.tmp / "runtimes" / "java" / "21.0.1"
        (self.jdk / "bin").mkdir(parents=True)
        (self.jdk / "bin" / "java.exe").write_text("", encoding="utf-8")
        self.box.add_installed("java", "21.0.1", self.jdk, "download")
        self.box.set_current("java", "21.0.1")

        self.root = self.tmp / "runtimes" / "neo4j" / "5.26.33"
        (self.root / "bin").mkdir(parents=True)
        for name in ("neo4j.bat", "neo4j-admin.bat", "cypher-shell.bat"):
            (self.root / "bin" / name).write_text("@echo off\r\n", encoding="gbk")
        self.box.add_installed("neo4j", "5.26.33", self.root, "download")
        self.box.set_current("neo4j", "5.26.33")

        self._restore = []

    def tearDown(self):
        for obj, name, original in reversed(self._restore):
            setattr(obj, name, original)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def patch(self, obj, name, value):
        self._restore.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)


class TestJavaRequirement(Neo4jTestCase):
    def test_official_version_matrix(self):
        """官方 Table 7：3.x→8、4.x→11、5.x→17、2025.01→21、2025.10+→21/25。"""
        cases = {
            "3.5.35": (8,),
            "4.4.48": (11,),
            "5.0.0": (17,),
            "5.14.0": (17, 21),
            "5.26.33": (17, 21),
            "2025.01.0": (21,),
            "2025.10.2": (21, 25),
            "2026.10.2": (21, 25),
        }
        for ver, allowed in cases.items():
            req = deps.java_requirement("neo4j", ver)
            self.assertEqual(req["allowed"], allowed, ver)

    def test_enterprise_suffix_does_not_change_requirement(self):
        req = deps.java_requirement("neo4j", "2026.10.2-enterprise")
        self.assertEqual(req["allowed"], (21, 25))

    def test_other_tools_have_no_java_requirement(self):
        self.assertIsNone(deps.java_requirement("java", "21.0.1"))
        self.assertIsNone(deps.java_requirement("maven", "3.9.9"))
        self.assertEqual(deps.java_major("1.8.0"), 8)
        self.assertEqual(deps.java_major("jdk-17.0.2+8"), 17)

    def test_check_java_ok(self):
        status = deps.check_java(self.box, "5.26.33")
        self.assertTrue(status["ok"])
        self.assertEqual(status["level"], "ok")
        self.assertEqual(status["java_major"], 21)

    def test_check_java_rejects_wrong_major(self):
        self.box.set_current("java", "1.8.0")
        self.box.add_installed("java", "1.8.0", self.jdk, "download")
        status = deps.check_java(self.box, "5.26.33")
        self.assertFalse(status["ok"])
        self.assertEqual(status["level"], "error")
        self.assertIn("官方要求", status["message"])

    def test_check_java_requires_selected_jdk(self):
        self.box.data["current"].pop("java", None)
        status = deps.check_java(self.box, "5.26.33")
        self.assertEqual(status["level"], "error")
        self.assertIn("未选择 JDK", status["message"])

    def test_build_java_env_injects_home_and_path(self):
        env = deps.build_java_env(self.box, {"NEO4J_HOME": str(self.root)})
        self.assertEqual(env["JAVA_HOME"], str(self.jdk))
        self.assertTrue(env["PATH"].startswith(str(self.jdk / "bin")))
        self.assertEqual(env["NEO4J_HOME"], str(self.root))


class TestNeo4jProvider(Neo4jTestCase):
    def setUp(self):
        super().setUp()
        self.provider = PROVIDERS["neo4j"]

    def test_registered_in_tool_order(self):
        self.assertIn("neo4j", TOOL_ORDER)
        self.assertIsNotNone(PROVIDERS.get("neo4j"))
        self.assertEqual(self.provider.bin_sub, "bin")
        self.assertIn("bin/neo4j.bat", self.provider.install_markers)

    def test_official_urls(self):
        self.assertEqual(
            self.provider.build_url("5.26.33"),
            "https://dist.neo4j.org/neo4j-community-5.26.33-windows.zip",
        )
        self.assertEqual(
            self.provider.build_url("2026.10.2-enterprise"),
            "https://dist.neo4j.org/neo4j-enterprise-2026.10.2-windows.zip",
        )
        # 手输版本号也按官方命名规则生成
        self.assertEqual(
            self.provider.build_url("4.4.99"),
            "https://dist.neo4j.org/neo4j-community-4.4.99-windows.zip",
        )

    def test_no_fake_domestic_mirror_but_official_short_link(self):
        urls = self.provider.build_urls("5.26.33", "cn")
        self.assertEqual(len(urls), 2)
        self.assertTrue(any("artifact.php?name=" in u for u in urls))
        self.assertTrue(any(u.endswith(".zip") for u in urls))

    def test_service_command_generations(self):
        # 4.x：install-service / uninstall-service / update-service
        self.assertEqual(self.provider.service_args("4.4.48", "install"), ["install-service"])
        self.assertEqual(self.provider.service_args("4.4.48", "uninstall"), ["uninstall-service"])
        self.assertEqual(self.provider.service_args("4.4.48", "update"), ["update-service"])
        # 5.x / 2025.x / 2026.x：windows-service install|uninstall|update
        for ver in ("5.26.33", "2025.10.2", "2026.10.2"):
            self.assertEqual(self.provider.service_args(ver, "install"),
                             ["windows-service", "install"])
            self.assertEqual(self.provider.service_args(ver, "update"),
                             ["windows-service", "update"])
        self.assertEqual(self.provider.service_args("5.26.33", "start"), ["start"])

    def test_initial_password_command_generations(self):
        self.assertEqual(
            self.provider.initial_password_args("4.4.48", "secret123"),
            ["set-initial-password", "secret123"],
        )
        self.assertEqual(
            self.provider.initial_password_args("5.2.0", "secret123"),
            ["set-initial-password", "secret123"],
        )
        self.assertEqual(
            self.provider.initial_password_args("5.3.0", "secret123"),
            ["dbms", "set-initial-password", "secret123"],
        )
        self.assertEqual(
            self.provider.initial_password_args("2026.10.2", "secret123"),
            ["dbms", "set-initial-password", "secret123"],
        )

    def test_edition_and_list_versions(self):
        self.assertEqual(self.provider.edition("5.26.33"), "community")
        self.assertEqual(self.provider.edition("5.26.33-enterprise"), "enterprise")
        items = self.provider.list_versions()
        self.assertGreaterEqual(len(items), 5)
        versions = [i["ver"] for i in items]
        self.assertIn("2026.10.2", versions)
        self.assertIn("2026.10.2-enterprise", versions)
        self.assertEqual(len(self.provider.list_versions("5.26")), 2)

    def test_custom_download_base_is_prepended_only_for_neo4j(self):
        self.box.data["neo4j_download_base"] = "https://mirror.example.com/neo4j/"
        urls = self.provider.build_urls("5.26.33", "default")
        custom = apply_custom_download_base(self.box, "neo4j", urls)
        self.assertEqual(custom[0],
                         "https://mirror.example.com/neo4j/neo4j-community-5.26.33-windows.zip")
        self.assertEqual(len(custom), len(urls) + 1)
        # 其它工具不受影响
        plain = ["https://example.com/a.zip"]
        self.assertEqual(apply_custom_download_base(self.box, "java", plain), plain)


class TestNeo4jInstance(Neo4jTestCase):
    def test_instance_dir_does_not_collide_with_version_root(self):
        inst = neo4jsvc.instance_dir(self.box, "5.26.33")
        self.assertNotEqual(inst, self.root)
        self.assertEqual(inst.name, "5.26.33")
        self.assertEqual(inst.parent.name, "neo4j-instances")

    def test_ports_are_stable_and_unique(self):
        self.assertEqual(neo4jsvc.instance_port(self.box, "5.26.33"), 7687)
        self.assertEqual(neo4jsvc.http_port(self.box, "5.26.33"), 7474)
        self.assertIn(":7474/browser/", neo4jsvc.browser_url(self.box, "5.26.33"))
        self.box.add_installed("neo4j", "4.4.48", self.tmp / "neo44", "download")
        self.assertEqual(neo4jsvc.instance_port(self.box, "4.4.48"), 7688)

    def test_conf_key_prefix_differs_by_generation(self):
        neo4jsvc.write_conf(self.box, "5.26.33")
        modern = neo4jsvc.conf_path(self.box, "5.26.33").read_text(encoding="utf-8")
        self.assertIn("server.bolt.listen_address=127.0.0.1:7687", modern)
        self.assertNotIn("dbms.connector.bolt", modern)
        self.assertIn("dbms.security.auth_enabled=true", modern)

        legacy_ver = "4.4.48"
        legacy_root = self.tmp / "runtimes" / "neo4j" / legacy_ver
        (legacy_root / "bin").mkdir(parents=True)
        self.box.add_installed("neo4j", legacy_ver, legacy_root, "download")
        neo4jsvc.write_conf(self.box, legacy_ver)
        legacy = neo4jsvc.conf_path(self.box, legacy_ver).read_text(encoding="utf-8")
        self.assertIn("dbms.connector.bolt.listen_address=127.0.0.1:", legacy)
        self.assertNotIn("server.bolt", legacy)

    def test_password_and_db_name_validation(self):
        self.assertIn("至少", neo4jsvc.validate_password("short"))
        self.assertEqual(neo4jsvc.validate_password("Str0ng!Pass"), "")
        self.assertIn("不能包含", neo4jsvc.validate_password("bad pass&word"))
        self.assertEqual(neo4jsvc.validate_db_name("mydb_1"), "")
        self.assertIn("字母开头", neo4jsvc.validate_db_name("1db"))
        self.assertIn("字母开头", neo4jsvc.validate_db_name("bad.name"))

    def test_cypher_quote_escapes(self):
        self.assertEqual(neo4jsvc._cypher_quote("a'b"), "'a\\'b'")
        self.assertEqual(neo4jsvc._cypher_quote("a\\b"), "'a\\\\b'")


class TestNeo4jOperations(Neo4jTestCase):
    def test_check_dependency_reports_ok(self):
        result = neo4jsvc.check_dependency(self.box, "5.26.33")
        self.assertTrue(result["ok"])
        self.assertEqual(result["required"], "Java 17 / 21")
        self.assertIn("Eclipse Temurin", result["message"])

    def test_community_edition_rejects_create_database(self):
        result = neo4jsvc.create_database(self.box, "5.26.33", "mydb", "secret123")
        self.assertFalse(result["ok"])
        self.assertEqual(result["level"], "info")
        self.assertIn("社区版", result["message"])
        self.assertIn("CREATE DATABASE", result["message"])

    def test_initialize_uses_version_specific_admin_command(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append((list(cmd), kwargs))
            return True, "ok"

        self.patch(neo4jsvc, "_run", fake_run)
        result = neo4jsvc.initialize(self.box, "5.26.33", "Str0ng!Pass")
        self.assertTrue(result["ok"], result["message"])
        self.assertEqual(result["user"], "neo4j")
        cmd, kwargs = calls[0]
        self.assertTrue(cmd[0].endswith("neo4j-admin.bat"))
        self.assertEqual(cmd[1:], ["dbms", "set-initial-password", "Str0ng!Pass"])
        self.assertEqual(kwargs["env"]["JAVA_HOME"], str(self.jdk))
        self.assertEqual(kwargs["env"]["NEO4J_CONF"],
                         str(neo4jsvc.instance_dir(self.box, "5.26.33")))
        # 密码不得出现在日志回调文本里
        self.assertIn("Str0ng!Pass", kwargs.get("masked", ()))

    def test_initialize_refuses_after_first_start(self):
        data = neo4jsvc.instance_dir(self.box, "5.26.33") / "data" / "databases"
        data.mkdir(parents=True)
        (data / "neo4j").mkdir()
        result = neo4jsvc.initialize(self.box, "5.26.33", "Str0ng!Pass")
        self.assertFalse(result["ok"])
        self.assertIn("首次启动前", result["message"])

    def test_change_password_uses_alter_current_user_via_stdin(self):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = list(cmd)
            captured["stdin"] = kwargs.get("stdin_text", "")
            captured["env"] = kwargs.get("env", {})
            return True, "ok"

        self.patch(neo4jsvc, "_run", fake_run)
        self.patch(neo4jsvc, "service_status", lambda box, ver: "运行中")
        result = neo4jsvc.change_password(self.box, "5.26.33", "oldPass123", "NewPass123")
        self.assertTrue(result["ok"], result["message"])
        self.assertIn("ALTER CURRENT USER SET PASSWORD FROM 'oldPass123' TO 'NewPass123'",
                      captured["stdin"])
        self.assertTrue(captured["cmd"][0].endswith("cypher-shell.bat"))
        self.assertNotIn("-p", captured["cmd"])
        self.assertEqual(captured["env"]["NEO4J_PASSWORD"], "oldPass123")

    def test_reset_password_always_restores_auth_config(self):
        """安全红线：即使重置失败，也不能把实例留在无认证状态。"""
        neo4jsvc.write_conf(self.box, "5.26.33")
        conf = neo4jsvc.conf_path(self.box, "5.26.33")
        original = conf.read_text(encoding="utf-8")

        self.patch(neo4jsvc, "service_status", lambda box, ver: "运行中")
        self.patch(neo4jsvc, "service_installed", lambda box=None, ver=None: True)
        self.patch(neo4jsvc, "stop_service", lambda box, ver, log_cb=None: {"ok": True})
        self.patch(neo4jsvc, "start_service", lambda box, ver, log_cb=None: {"ok": True})
        self.patch(neo4jsvc, "_cypher", lambda *a, **kw: (False, "connection refused"))
        self.patch(neo4jsvc.time, "sleep", lambda _seconds: None)

        result = neo4jsvc.reset_password(self.box, "5.26.33", "NewPass123")
        self.assertFalse(result["ok"])
        restored = conf.read_text(encoding="utf-8")
        self.assertEqual(restored, original)
        self.assertIn("dbms.security.auth_enabled=true", restored)
        self.assertNotIn("auth_enabled=false", restored)

    def test_reset_password_success_path(self):
        neo4jsvc.write_conf(self.box, "5.26.33")
        conf = neo4jsvc.conf_path(self.box, "5.26.33")
        original = conf.read_text(encoding="utf-8")
        statements = []

        def fake_cypher(box, ver, statement, **kwargs):
            statements.append(statement)
            # 恢复窗口内确认认证确实被临时禁用
            self.assertIn("dbms.security.auth_enabled=false", conf.read_text(encoding="utf-8"))
            return True, "ok"

        self.patch(neo4jsvc, "service_status", lambda box, ver: "已停止")
        self.patch(neo4jsvc, "service_installed", lambda box=None, ver=None: True)
        self.patch(neo4jsvc, "stop_service", lambda box, ver, log_cb=None: {"ok": True})
        self.patch(neo4jsvc, "start_service", lambda box, ver, log_cb=None: {"ok": True})
        self.patch(neo4jsvc, "_cypher", fake_cypher)

        result = neo4jsvc.reset_password(self.box, "5.26.33", "NewPass123")
        self.assertTrue(result["ok"], result["message"])
        self.assertIn("ALTER USER neo4j SET PASSWORD 'NewPass123' CHANGE NOT REQUIRED",
                      statements[0])
        self.assertEqual(conf.read_text(encoding="utf-8"), original)

    def test_service_commands_are_version_aware(self):
        commands = []

        def fake_run(cmd, **kwargs):
            commands.append(list(cmd))
            if "sc" == str(cmd[0]).lower():
                return False, "1060"  # 服务未安装
            return True, "ok"

        self.patch(neo4jsvc, "_run", fake_run)
        self.patch(neo4jsvc, "service_installed", lambda box=None, ver=None: False)
        result = neo4jsvc.install_service(self.box, "5.26.33")
        self.assertTrue(result["ok"], result["message"])
        neo4j_cmds = [c for c in commands if c[0].endswith("neo4j.bat")]
        self.assertEqual(neo4j_cmds[0][1:], ["windows-service", "install"])

        commands.clear()
        neo4jsvc.update_service(self.box, "5.26.33")
        update_cmd = next(c for c in commands if c[0].endswith("neo4j.bat"))
        self.assertEqual(update_cmd[1:], ["windows-service", "update"])


class GuessVersionTestCase(unittest.TestCase):
    """导入本地 zip 时，从文件名推断版本号必须干净（否则 Neo4j 的 JDK 依赖 /
    服务命令分代会失效）。"""

    def test_neo4j_community_filename(self):
        self.assertEqual(
            guess_version_from_name("neo4j-community-5.26.33-windows.zip"),
            "5.26.33-community",
        )

    def test_neo4j_enterprise_filename(self):
        self.assertEqual(
            guess_version_from_name("neo4j-enterprise-2025.10.1-windows.zip"),
            "2025.10.1-enterprise",
        )

    def test_other_tools_filename(self):
        self.assertEqual(guess_version_from_name("node-v18.20.4-win-x64.zip"), "18.20.4")
        self.assertEqual(guess_version_from_name("python-3.12.10-embed-amd64.zip"), "3.12.10")
        self.assertEqual(guess_version_from_name("maven-3.9.9-bin.zip"), "3.9.9")

    def test_never_empty(self):
        self.assertTrue(guess_version_from_name("some-odd-name.zip"))


class DownloadProxyTestCase(unittest.TestCase):
    """下载代理设置：仅接受 http/https，空串关闭（回退系统代理）。"""

    def _reset(self):
        set_proxy("")

    def setUp(self):
        self._reset()

    def tearDown(self):
        self._reset()

    def test_set_proxy_accepts_http_https(self):
        set_proxy("http://127.0.0.1:7890")
        self.assertEqual(downloader._PROXY, "http://127.0.0.1:7890")
        set_proxy("https://proxy.example.com:443")
        self.assertEqual(downloader._PROXY, "https://proxy.example.com:443")

    def test_set_proxy_rejects_other_schemes(self):
        set_proxy("ftp://evil.example.com")
        self.assertEqual(downloader._PROXY, "")
        set_proxy("file:///etc/passwd")
        self.assertEqual(downloader._PROXY, "")

    def test_set_proxy_empty_clears(self):
        set_proxy("http://127.0.0.1:7890")
        set_proxy("   ")
        self.assertEqual(downloader._PROXY, "")
        set_proxy(None)
        self.assertEqual(downloader._PROXY, "")

    def test_open_request_uses_proxy_handler_when_set(self):
        set_proxy("http://127.0.0.1:7890")
        calls = {}

        def fake_build_opener(*handlers):
            calls["handlers"] = handlers
            return FakeOpener()

        def fake_urlopen(*a, **k):
            calls["urlopen_default"] = True
            return None

        with unittest.mock.patch.object(downloader.urllib.request, "build_opener", fake_build_opener), \
                unittest.mock.patch.object(downloader.urllib.request, "urlopen", fake_urlopen):
            downloader._open_request(unittest.mock.MagicMock(), 10)
        self.assertNotIn("urlopen_default", calls)
        self.assertEqual(len(calls["handlers"]), 1)
        self.assertIsInstance(calls["handlers"][0], downloader.urllib.request.ProxyHandler)

    def test_open_request_falls_back_to_default_when_no_proxy(self):
        set_proxy("")
        calls = {}

        def fake_build_opener(*handlers):
            calls["build_opener"] = True
            return FakeOpener()

        def fake_urlopen(*a, **k):
            calls["urlopen_default"] = True
            return None

        with unittest.mock.patch.object(downloader.urllib.request, "build_opener", fake_build_opener), \
                unittest.mock.patch.object(downloader.urllib.request, "urlopen", fake_urlopen):
            downloader._open_request(unittest.mock.MagicMock(), 10)
        self.assertTrue(calls.get("urlopen_default"))
        self.assertNotIn("build_opener", calls)


class FakeOpener:
    def open(self, request, timeout=None):
        return None


class AsciiBridgeTestCase(unittest.TestCase):
    """非 ASCII 路径桥接：Neo4j 启动器会把中文路径转义成 \\uXXXX 字面量再用，
    DevBox 必须把传给 Neo4j 的全部路径（环境变量 / 命令行 / conf 内容）
    映射到 runtime_dir 的 ASCII junction 上。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_bridge_"))
        # 把 runtime_dir 放进中文子目录，模拟用户把数据目录建在中文路径下
        self.runtime = self.tmp / "运行库" / "runtimes"
        self.box = Box(self.tmp / "box.json")
        self.box.data["runtime_dir"] = str(self.runtime)

        self.jdk = self.runtime / "java" / "21.0.1"
        (self.jdk / "bin").mkdir(parents=True)
        (self.jdk / "bin" / "java.exe").write_text("", encoding="utf-8")
        self.box.add_installed("java", "21.0.1", self.jdk, "download")
        self.box.set_current("java", "21.0.1")

        self.root = self.runtime / "neo4j" / "5.26.33"
        (self.root / "bin").mkdir(parents=True)
        for name in ("neo4j.bat", "neo4j-admin.bat", "cypher-shell.bat"):
            (self.root / "bin" / name).write_text("@echo off\r\n", encoding="gbk")
        self.box.add_installed("neo4j", "5.26.33", self.root, "download")
        self.box.set_current("neo4j", "5.26.33")

        self._restore = []
        self._links = []

    def tearDown(self):
        for obj, name, original in reversed(self._restore):
            setattr(obj, name, original)
        # 清理测试期间真实创建的 junction（只删链接不删目标）
        import app.neo4jsvc as svc
        digest = hashlib.md5(str(self.runtime).lower().encode("utf-8")).hexdigest()[:10]
        for base in svc._bridge_base_candidates():
            link = Path(base) / ("neo4j-" + digest)
            if link.exists():
                try:
                    link.rmdir()
                except OSError:
                    pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def patch(self, obj, name, value):
        self._restore.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    # ------------------------------------------------------------------ #

    def test_needs_ascii_bridge_detects_non_ascii(self):
        self.assertTrue(svc._needs_ascii_bridge(r"D:\环境管理\data"))
        self.assertFalse(svc._needs_ascii_bridge(r"D:\DevBox\data"))

    def test_ascii_runtime_skips_bridge(self):
        """runtime_dir 本身是 ASCII 时不建 junction，路径原样传递。"""
        self.box.data["runtime_dir"] = str(self.tmp / "runtimes")
        env = svc._neo4j_env(self.box, "5.26.33")
        self.assertEqual(env["NEO4J_HOME"], str(self.root))
        self.assertEqual(env["NEO4J_CONF"], str(svc.instance_dir(self.box, "5.26.33")))

    def test_chinese_runtime_bridges_env(self):
        """中文 runtime_dir 时 NEO4J_HOME / NEO4J_CONF 必须是纯 ASCII 且指向桥接根。"""
        env = svc._neo4j_env(self.box, "5.26.33")
        home, conf = env["NEO4J_HOME"], env["NEO4J_CONF"]
        self.assertTrue(svc._is_pure_ascii(home), home)
        self.assertTrue(svc._is_pure_ascii(conf), conf)
        self.assertTrue(home.lower().endswith("neo4j\\5.26.33"), home)
        self.assertTrue(conf.lower().endswith("neo4j-instances\\5.26.33"), conf)

    def test_conf_lines_are_pure_ascii(self):
        """写入 neo4j.conf 的 directories.* 路径值必须纯 ASCII（注释可为中文）。"""
        lines = svc._conf_lines(self.box, "5.26.33")
        body = "\n".join(lines)
        for key in ("server.directories.data", "server.directories.logs",
                    "server.directories.plugins"):
            self.assertIn(key + "=", body)
        values = [line.split("=", 1)[1] for line in lines
                  if line.startswith("server.directories.")]
        self.assertEqual(len(values), 3)
        for value in values:
            self.assertTrue(svc._is_pure_ascii(value), value)

    def test_commands_use_ascii_bin(self):
        """bat 命令路径必须经桥接（cypher-shell 由 %~dp0 推导类路径）。"""
        for maker in (svc._cmd, svc._admin_cmd):
            cmd = maker(self.box, "5.26.33", "start")
            self.assertTrue(svc._is_pure_ascii(cmd[0]), cmd[0])
        shell = svc._shell_cmd(self.box, "5.26.33")
        self.assertTrue(svc._is_pure_ascii(shell[0]), shell[0])

    def test_bridge_falls_back_when_junction_unavailable(self):
        """junction 创建失败（权限/非 Windows）时回退真实路径，不得崩溃。"""
        def boom(target, link):
            raise OSError("no permission")

        self.patch(svc, "_winapi_create_junction", boom)
        env = svc._neo4j_env(self.box, "5.26.33")
        self.assertEqual(env["NEO4J_HOME"], str(self.root))

    def test_stale_junction_is_recreated(self):
        """junction 指错目标时自动重建（防 runtime_dir 变更后残留旧链接）。"""
        import app.neo4jsvc as svc
        link_root = svc._ascii_bridge(self.box)
        self.assertIsNotNone(link_root)
        # 把链接指到别处，再取一次应被修正
        link = Path(link_root)
        link.rmdir()
        other = self.tmp / "elsewhere"
        other.mkdir(exist_ok=True)
        svc._winapi_create_junction(str(other), str(link))
        rebuilt = svc._ascii_bridge(self.box)
        self.assertIsNotNone(rebuilt)
        target = os.readlink(str(link))
        if target.startswith("\\\\?\\"):
            target = target[4:]
        self.assertEqual(target.lower().rstrip("\\/"),
                         str(self.runtime).lower().rstrip("\\/"))


if __name__ == "__main__":
    unittest.main()
