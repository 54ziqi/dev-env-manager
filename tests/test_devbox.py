# -*- coding: utf-8 -*-
"""DevBox 核心逻辑自动化测试（不触碰真实注册表/PATH/系统环境变量，也不联网）。

覆盖：
- config.Box：默认值合并、mirror 默认 cn、安装记录增删查、当前版本、原子保存。
- providers：build_urls 镜像/官方排序、install_markers、Adoptium 直链改写。
- Redis 版本源：官方发行版与社区 Windows 构建的合并/过滤/排序/离线回退。
- downloader：validate_zip_package（合法/错包/损坏）、unpack 路径遍历拦截、
  源码包（tar.gz）拦截、download_any 多源回退与半成品清理（monkeypatch，不联网）。
- redissvc：服务名/端口纯逻辑 + 新旧构建的 conf 编码与服务包装器识别。
- shim：bat 渲染（%% 转义、tool/exe 替换）+ 真实 cmd 端到端 JAVA_HOME 注入（临时目录）。
- mysqlsvc：service_name / instance_port / _sql_escape 纯逻辑。
- 图形界面（PySide6）的冒烟与交互测试见 ``tests/test_ui.py``。

运行：python -m unittest tests.test_devbox -v
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import downloader, mysqlsvc, providers, redissvc, shim  # noqa: E402
from app.config import Box  # noqa: E402


def _make_zip(members):
    """构造内存 zip，members 为 {成员名: 字节}，返回 bytes。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_cfg_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_defaults_and_mirror(self):
        box = Box(self.tmp / "box.json")
        self.assertEqual(box.data.get("mirror"), "cn")
        self.assertTrue(box.data["runtime_dir"].endswith("runtimes"))
        self.assertTrue((self.tmp).is_dir())

    def test_installed_and_current_roundtrip(self):
        box = Box(self.tmp / "box.json")
        box.add_installed("java", "17.0.1", self.tmp / "jdk17", "download")
        self.assertIsNotNone(box.find_installed("java", "17.0.1"))
        box.set_current("java", "17.0.1")
        self.assertEqual(box.current("java"), "17.0.1")
        # 重新加载验证持久化
        box2 = Box(self.tmp / "box.json")
        self.assertEqual(box2.current("java"), "17.0.1")
        self.assertIsNotNone(box2.find_installed("java", "17.0.1"))
        # 去重：同版本再添加更新而非新增
        box2.add_installed("java", "17.0.1", self.tmp / "jdk17b", "import")
        self.assertEqual(len(box2.installed_list("java")), 1)
        self.assertEqual(box2.find_installed("java", "17.0.1")["source"], "import")
        box2.remove_installed("java", "17.0.1")
        self.assertIsNone(box2.find_installed("java", "17.0.1"))


class TestProviders(unittest.TestCase):
    def test_install_markers(self):
        expect = {
            "java": ["bin/java.exe"],
            "node": ["node.exe"],
            "python": ["python.exe"],
            "php": ["php.exe"],
            "maven": ["bin/mvn.cmd"],
            "mysql": ["bin/mysqld.exe"],
        }
        for tool, markers in expect.items():
            self.assertEqual(providers.PROVIDERS[tool].install_markers, markers, tool)

    def test_build_urls_cn_mirror_first_official_last(self):
        for tool, ver in [("node", "20.20.2"), ("python", "3.12.4"),
                          ("maven", "3.9.9")]:
            urls = providers.PROVIDERS[tool].build_urls(ver, "cn")
            self.assertGreaterEqual(len(urls), 2, tool)
            first = urls[0]
            self.assertTrue(
                ("mirrors" in first) or ("npmmirror" in first),
                "%s 首选应为国内镜像: %s" % (tool, first),
            )
            last = urls[-1]
            self.assertTrue(
                ("nodejs.org" in last) or ("python.org" in last)
                or ("apache.org" in last) or ("mysql.com" in last),
                "%s 末位应为官方源: %s" % (tool, last),
            )

    def test_build_urls_default_official_first(self):
        urls = providers.PROVIDERS["node"].build_urls("20.20.2", "default")
        self.assertIn("nodejs.org", urls[0])

    def test_php_no_mirror(self):
        urls = providers.PROVIDERS["php"].build_urls("8.3.6", "cn")
        self.assertTrue(all("windows.php.net" in u for u in urls))

    def test_mysql_uses_official_cdn(self):
        # MySQL 无可用国内镜像：build_urls 应直接给官方 CDN（cdn.mysql.com）。
        urls = providers.PROVIDERS["mysql"].build_urls("8.0.37", "cn")
        self.assertTrue(urls)
        self.assertIn("cdn.mysql.com", urls[0])
        self.assertIn("mysql-8.0.37-winx64.zip", urls[0])
        # 手动输入版本走模板，按 series 分目录，同样指向 CDN
        u = providers.PROVIDERS["mysql"].build_url("8.4.0")
        self.assertIn("cdn.mysql.com/Downloads/MySQL-8.4/", u)

    def test_adoptium_mirror_rewrite(self):
        gh = ("https://github.com/adoptium/temurin17-binaries/releases/download/"
              "jdk-17.0.11%2B9/OpenJDK17U-jdk_x64_windows_hotspot_17.0.11_9.zip")
        mm = providers._adoptium_mirrors(gh)
        self.assertEqual(len(mm), 1)
        self.assertIn("mirrors.tuna.tsinghua.edu.cn/Adoptium/17/jdk/x64/windows", mm[0])
        self.assertTrue(mm[0].endswith("OpenJDK17U-jdk_x64_windows_hotspot_17.0.11_9.zip"))
        # 非 zip / 非 github 不改写
        self.assertEqual(providers._adoptium_mirrors("https://example.com/x.msi"), [])
        self.assertEqual(providers._adoptium_mirrors(""), [])

    def test_java_mirror_urls_via_official(self):
        official = ("https://github.com/adoptium/temurin21-binaries/releases/download/"
                    "jdk-21.0.1%2B12/OpenJDK21U-jdk_x64_windows_hotspot_21.0.1_12.zip")
        mm = providers.PROVIDERS["java"].mirror_urls("21.0.1", official)
        self.assertIn("/Adoptium/21/jdk/x64/windows/", mm[0])


class TestRedisProvider(unittest.TestCase):
    """Redis 版本源：官方发行版索引 + 社区 Windows 构建的合并逻辑。"""

    def setUp(self):
        self.provider = providers.PROVIDERS["redis"]
        self._orig_get = providers._http_get

    def tearDown(self):
        providers._http_get = self._orig_get

    def test_uses_community_build(self):
        # 仅 6.0+ 走社区构建；3.x/4.x/5.x 仍是 tporadowski/MicrosoftArchive 移植版
        self.assertFalse(self.provider.uses_community_build("3.2.100"))
        self.assertFalse(self.provider.uses_community_build("5.0.14.1"))
        self.assertTrue(self.provider.uses_community_build("6.0.17"))
        self.assertTrue(self.provider.uses_community_build("8.10.3"))
        self.assertFalse(self.provider.uses_community_build(""))
        self.assertFalse(self.provider.uses_community_build("abc"))

    def test_build_url_by_build_kind(self):
        # 静态表命中：沿用移植版直链
        self.assertIn("tporadowski", self.provider.build_url("5.0.14.1"))
        # 社区构建：指向 redis-windows 的带服务包装器包
        u = self.provider.build_url("8.10.3")
        self.assertIn("redis-windows/redis-windows/releases/download/8.10.3/", u)
        self.assertTrue(u.endswith("-Windows-x64-msys2-with-Service.zip"))
        # 手输老版本号仍走 tporadowski 模板
        self.assertIn("tporadowski", self.provider.build_url("4.0.14.2"))

    def test_mirror_urls_are_prefixed(self):
        official = self.provider.build_url("8.10.3")
        mirrors = self.provider.mirror_urls("8.10.3", official)
        self.assertTrue(mirrors)
        for m in mirrors:
            self.assertNotEqual(m, official)
            self.assertTrue(m.endswith(official), m)
        # 国内镜像偏好：镜像在前、官方兜底在末位
        urls = self.provider.build_urls("8.10.3", "cn")
        self.assertEqual(urls[-1], official)
        self.assertIn("ghfast.top", urls[0])

    def test_list_versions_merges_official_and_windows_build(self):
        official_html = (
            b"<a href='redis-8.10.3.tar.gz'>a</a>"
            b"<a href='redis-6.0.17.tar.gz'>c</a>"
            b"<a href='redis-9.9.9-rc1.tar.gz'>b</a>"
        )
        gh = json.dumps([
            {"tag_name": "8.10.3", "assets": [
                {"name": "Redis-8.10.3-Windows-x64-msys2.zip",
                 "browser_download_url": "https://x/plain.zip", "size": 10},
                {"name": "Redis-8.10.3-Windows-x64-msys2-with-Service.zip",
                 "browser_download_url": "https://x/svc.zip", "size": 20},
            ]},
            {"tag_name": "6.0.17", "assets": [
                {"name": "Redis-6.0.17-Windows-x64-msys2.zip",
                 "browser_download_url": "https://x/6.zip", "size": 5},
            ]},
            # 官方索引页里没有的 tag（误打/预发布）必须被过滤
            {"tag_name": "7.0.0", "assets": [
                {"name": "Redis-7.0.0-Windows-x64-msys2.zip",
                 "browser_download_url": "https://x/7.zip", "size": 5},
            ]},
        ]).encode("utf-8")

        def fake_get(url):
            return official_html if "download.redis.io" in url else gh

        providers._http_get = fake_get
        items = self.provider.list_versions()
        vers = [i["ver"] for i in items]
        self.assertIn("8.10.3", vers)
        self.assertIn("6.0.17", vers)
        self.assertIn("5.0.14.1", vers)
        self.assertNotIn("7.0.0", vers)
        # 从新到旧排序（新版在最前，离线静态老版本在最后）
        self.assertEqual(vers[0], "8.10.3")
        self.assertEqual(vers, sorted(vers, key=providers._ver_sort_key, reverse=True))
        # 同版本优先 with-Service 包，并带资产大小
        item = [i for i in items if i["ver"] == "8.10.3"][0]
        self.assertTrue(item["url"].endswith("svc.zip"))
        self.assertEqual(item["size"], 20)

    def test_list_versions_filters_by_query(self):
        providers._http_get = lambda url: None
        vers = [i["ver"] for i in self.provider.list_versions("5.")]
        self.assertEqual(vers, ["5.0.14.1"])

    def test_list_versions_offline_fallback(self):
        # 完全断网：保留静态表，且不抛异常
        providers._http_get = lambda url: None
        vers = [i["ver"] for i in self.provider.list_versions()]
        self.assertEqual(vers, ["5.0.14.1", "4.0.14.3", "3.2.100"])

    def test_official_page_parse_ignores_prerelease(self):
        html = (
            b"redis-8.10.3.tar.gz redis-8.8.0.tar.gz "
            b"redis-8.8.4.tar.gz redis-9.0-rc1.tar.gz"
        )
        self.assertEqual(
            providers._REDIS_OFFICIAL_VER_RE.findall(html.decode("utf-8")),
            ["8.10.3", "8.8.0", "8.8.4"],
        )


class TestDownloader(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_dl_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_validate_zip_valid_and_wrong_and_damaged(self):
        good = self.tmp / "good.zip"
        good.write_bytes(_make_zip({"jdk-17/bin/java.exe": b"x", "jdk-17/README": b"y"}))
        # 合法且含 marker
        names = downloader.validate_zip_package(good, ["bin/java.exe"])
        self.assertTrue(any("java.exe" in n for n in names))
        # 错包：marker 不存在
        with self.assertRaises(ValueError):
            downloader.validate_zip_package(good, ["node.exe"])
        # 损坏/非 zip
        bad = self.tmp / "bad.zip"
        bad.write_bytes(b"not a zip file")
        with self.assertRaises(ValueError):
            downloader.validate_zip_package(bad, ["node.exe"])
        # 文件不存在
        with self.assertRaises(ValueError):
            downloader.validate_zip_package(self.tmp / "missing.zip", ["node.exe"])

    def test_source_archive_rejected_with_hint(self):
        # 官方 download.redis.io/releases/ 只给 tar.gz 源码包，必须给出可操作的中文提示
        tgz = self.tmp / "redis-8.10.3.tar.gz"
        tgz.write_bytes(b"\x1f\x8b\x08\x00rest-of-gzip")
        with self.assertRaises(ValueError) as ctx:
            downloader.validate_zip_package(tgz, ["redis-server.exe"])
        self.assertIn("源码", str(ctx.exception))
        self.assertIn("Windows", str(ctx.exception))

        with self.assertRaises(ValueError):
            downloader.unpack(tgz, self.tmp / "out_src")
        self.assertFalse((self.tmp / "out_src").exists())

        # 后缀被改成 .zip 也要靠魔数拦住（避免只靠文件名判断）
        disguised = self.tmp / "redis.zip"
        disguised.write_bytes(b"\x1f\x8b\x08\x00rest-of-gzip")
        with self.assertRaises(ValueError):
            downloader.validate_zip_package(disguised, [])

    def test_unpack_rejects_path_traversal(self):
        evil = self.tmp / "evil.zip"
        evil.write_bytes(_make_zip({"../escape.txt": b"boom", "ok.txt": b"fine"}))
        target = self.tmp / "out"
        with self.assertRaises(ValueError):
            downloader.unpack(evil, target)
        # 拒绝后不得解压任何文件
        self.assertFalse((target / "ok.txt").exists())
        self.assertFalse((self.tmp / "escape.txt").exists())

    def test_unpack_ok(self):
        z = self.tmp / "ok.zip"
        z.write_bytes(_make_zip({"dir/a.txt": b"1"}))
        target = self.tmp / "out2"
        downloader.unpack(z, target)
        self.assertTrue((target / "dir" / "a.txt").is_file())

    def test_download_any_fallback(self):
        """monkeypatch download：前两个源失败，第三个成功，验证顺序与清理。"""
        orig = downloader.download
        attempted = []

        def fake_download(url, dest, cb=None):
            attempted.append(url)
            if "fail" in url:
                # 模拟下载中途失败并留下半成品
                Path(dest).write_bytes(b"partial")
                raise RuntimeError("网络错误")
            Path(dest).write_bytes(b"complete")
            return Path(dest)

        downloader.download = fake_download
        try:
            dest = self.tmp / "pkg.zip"
            result = downloader.download_any(
                ["http://a/fail1", "http://b/fail2", "http://c/ok"], dest
            )
            self.assertEqual(attempted, ["http://a/fail1", "http://b/fail2", "http://c/ok"])
            self.assertEqual(Path(result).read_bytes(), b"complete")
        finally:
            downloader.download = orig

    def test_download_any_all_fail(self):
        orig = downloader.download

        def fake_download(url, dest, cb=None):
            raise RuntimeError("down")

        downloader.download = fake_download
        try:
            with self.assertRaises(RuntimeError):
                downloader.download_any(["http://a", "http://b"], self.tmp / "x.zip")
        finally:
            downloader.download = orig

    def test_download_any_empty(self):
        with self.assertRaises(RuntimeError):
            downloader.download_any([], self.tmp / "x.zip")


class TestShim(unittest.TestCase):
    def test_render_bat_escaping(self):
        text = shim._render_bat("java", "java.exe")
        # 模板格式化后：for 变量为 %%a，%~dp0、%T%、%* 正确，且无残留 %(tool)s
        self.assertIn("%%a", text)
        self.assertIn("%~dp0shim.cfg", text)
        self.assertIn('findstr /b /i "java_bin="', text)
        self.assertIn("java.exe", text)
        self.assertNotIn("%(tool)s", text)
        self.assertNotIn("%%T%%", text)  # 应已还原为 %T%
        self.assertIn("%T%", text)

    def test_java_home_injection_end_to_end(self):
        """临时中文目录 + 系统代码页 shim.cfg/bat，真实 cmd 运行，验证 JAVA_HOME 注入与中文路径。"""
        tmp = Path(tempfile.mkdtemp(prefix="devbox_shim_"))
        try:
            enc = shim._cmd_encoding()
            jdk = tmp / "环境管理" / "data" / "runtimes" / "java" / "21.0.1"
            mvnbin = tmp / "环境管理" / "data" / "runtimes" / "maven" / "3.9.9" / "bin"
            jdk.mkdir(parents=True)
            mvnbin.mkdir(parents=True)
            (mvnbin / "mvn.cmd").write_text(
                "@echo off\r\necho JH=%JAVA_HOME%\r\n", encoding="ascii")
            shim_dir = tmp / "shim"
            shim_dir.mkdir()
            (shim_dir / "shim.cfg").write_text(
                "%s\nmaven_bin=%s\njava_home=%s\n" % (shim._CFG_HEADER, mvnbin, jdk),
                encoding=enc)
            bat = shim_dir / "mvn.bat"
            text = shim._render_bat("maven", "mvn.cmd").replace("\r\n", "\n").replace("\n", "\r\n")
            bat.write_bytes(text.encode(enc))
            r = subprocess.run(["cmd", "/c", str(bat)], capture_output=True,
                               text=True, encoding=enc, errors="replace",
                               cwd=str(shim_dir),
                               creationflags=subprocess.CREATE_NO_WINDOW)
            out = (r.stdout or "") + (r.stderr or "")
            self.assertNotIn("目标不存在", out)
            self.assertIn("JH=%s" % jdk, out)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


class TestMysqlsvc(unittest.TestCase):
    def test_service_name(self):
        self.assertEqual(mysqlsvc.service_name("8.0.40"), "MySQL80_8_0_40")

    def test_instance_port_stable(self):
        tmp = Path(tempfile.mkdtemp(prefix="devbox_my_"))
        try:
            box = Box(tmp / "box.json")
            box.add_installed("mysql", "8.0.36", tmp / "a", "download")
            box.add_installed("mysql", "8.0.40", tmp / "b", "download")
            # 排序后 8.0.36 在前 -> 3306，8.0.40 -> 3307
            self.assertEqual(mysqlsvc.instance_port(box, "8.0.36"), 3306)
            self.assertEqual(mysqlsvc.instance_port(box, "8.0.40"), 3307)
            # 幂等：重复调用结果一致
            self.assertEqual(mysqlsvc.instance_port(box, "8.0.40"), 3307)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_sql_escape(self):
        self.assertEqual(mysqlsvc._sql_escape("a'b"), "a\\'b")
        self.assertEqual(mysqlsvc._sql_escape("a\\b"), "a\\\\b")

    def test_write_my_ini_chinese_path_encoding(self):
        """回归：my.ini 编码跟随系统 ACP，含中文路径能被 mysqld 正确解码。"""
        tmp = Path(tempfile.mkdtemp(prefix="devbox_ini_"))
        try:
            box = Box(tmp / "box.json")
            root = tmp / "环境管理" / "data" / "runtimes" / "mysql" / "8.0.37"
            root.mkdir(parents=True)
            box.add_installed("mysql", "8.0.37", root, "download")
            ini = mysqlsvc.write_my_ini(box, "8.0.37")
            raw = ini.read_bytes()
            # 按系统 ANSI 代码页（_ini_encoding）解码应得到正确中文路径
            enc = mysqlsvc._ini_encoding()
            text = raw.decode(enc)
            self.assertIn("环境管理", text)
            self.assertIn("basedir=%s" % str(root).replace("\\", "/"), text)
            # 传统代码页（如 GBK）下不应是合法 UTF-8，防止 mysqld 按 ACP 误读
            if enc != "utf-8":
                with self.assertRaises(UnicodeDecodeError):
                    raw.decode("utf-8")
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_write_my_ini_with_init_file(self):
        """回归：传入 init_file 时写入 init-file= 行（重置密码单实例方案）。"""
        tmp = Path(tempfile.mkdtemp(prefix="devbox_ini2_"))
        try:
            box = Box(tmp / "box.json")
            root = tmp / "runtimes" / "mysql" / "8.0.37"
            root.mkdir(parents=True)
            box.add_installed("mysql", "8.0.37", root, "download")
            init_sql = root / "data" / "_devbox_reset.sql"
            ini = mysqlsvc.write_my_ini(box, "8.0.37", init_file=init_sql)
            text = ini.read_bytes().decode(mysqlsvc._ini_encoding())
            self.assertIn("init-file=%s" % str(init_sql).replace("\\", "/"), text)
            # 不传 init_file 时不应包含该行（重置后恢复干净配置）
            ini2 = mysqlsvc.write_my_ini(box, "8.0.37")
            self.assertNotIn(
                "init-file=", ini2.read_bytes().decode(mysqlsvc._ini_encoding())
            )
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_run_sql_uses_no_defaults_explicit_host_port(self):
        """回归：客户端 SQL 走 --no-defaults + 显式 -h/-P，避免中文 defaults-file 路径报错。"""
        import shutil
        tmp = Path(tempfile.mkdtemp(prefix="devbox_sql_"))
        try:
            box = Box(tmp / "box.json")
            box.data["runtime_dir"] = str(tmp / "runtimes")
            root = tmp / "runtimes" / "mysql" / "8.0.37"
            (root / "bin").mkdir(parents=True)
            (root / "bin" / "mysql.exe").write_bytes(b"MZ")
            box.add_installed("mysql", "8.0.37", root, "download")

            captured = {}
            orig_run = mysqlsvc._run
            try:
                mysqlsvc._run = lambda cmd, **k: (
                    captured.__setitem__("cmd", [str(c) for c in cmd]) or (True, "")
                )
                mysqlsvc._run_sql(box, "8.0.37", "SELECT 1;", "root", "pw")
            finally:
                mysqlsvc._run = orig_run

            cmd = captured["cmd"]
            self.assertIn("--no-defaults", cmd)
            self.assertIn("-h", cmd)
            self.assertIn("127.0.0.1", cmd)
            self.assertIn("-P", cmd)
            self.assertIn("3306", cmd)
            self.assertFalse(any(c.startswith("--defaults-file") for c in cmd))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestMysqlPassword(unittest.TestCase):
    """root 密码修改/重置：逻辑分支与编排（外部命令打桩，不触碰真实 MySQL/服务）。"""

    def setUp(self):
        import shutil
        self._shutil = shutil
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_pwd_"))
        self.box = Box(self.tmp / "box.json")
        self.box.data["runtime_dir"] = str(self.tmp / "runtimes")
        self.root = self.tmp / "runtimes" / "mysql" / "8.0.37"
        (self.root / "bin").mkdir(parents=True)
        (self.root / "bin" / "mysqld.exe").write_bytes(b"MZ")
        (self.root / "data" / "mysql").mkdir(parents=True)
        self.box.add_installed("mysql", "8.0.37", self.root, "download")

        self._saved = {}
        for name in ("_run", "_run_sql", "_service_exists", "_ensure_stopped",
                     "start_service", "_wait_service_running", "_verify_password",
                     "_apply_via_temp_instance", "_tail_text"):
            self._saved[name] = getattr(mysqlsvc, name)

    def tearDown(self):
        for name, fn in self._saved.items():
            setattr(mysqlsvc, name, fn)
        self._shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------- 修改密码 ------------------------- #

    def test_set_root_password_rejects_empty_new(self):
        res = mysqlsvc.set_root_password(self.box, "8.0.37", "", "old")
        self.assertFalse(res["ok"])
        self.assertIn("不能为空", res["message"])

    def test_set_root_password_builds_escaped_alter_user(self):
        captured = {}
        mysqlsvc._run_sql = lambda box, ver, sql, user, password, log_cb=None: (
            captured.update(sql=sql, user=user, password=password) or (True, "")
        )
        res = mysqlsvc.set_root_password(
            self.box, "8.0.37", "n3w'p\\w", "old'pwd"
        )
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(captured["user"], "root")
        self.assertEqual(captured["password"], "old'pwd")
        self.assertIn(
            "ALTER USER 'root'@'localhost' IDENTIFIED BY 'n3w\\'p\\\\w';",
            captured["sql"],
        )
        self.assertIn("FLUSH PRIVILEGES;", captured["sql"])

    def test_set_root_password_wrong_old_password_hints_reset(self):
        mysqlsvc._run_sql = lambda *a, **k: (
            False, "ERROR 1045 (28000): Access denied for user 'root'@'localhost'"
        )
        res = mysqlsvc.set_root_password(self.box, "8.0.37", "new", "wrong")
        self.assertFalse(res["ok"])
        self.assertIn("当前密码不正确", res["message"])
        self.assertIn("重置密码", res["message"])

    def test_set_root_password_generic_failure_returns_output(self):
        mysqlsvc._run_sql = lambda *a, **k: (False, "ERROR 2002: Can't connect")
        res = mysqlsvc.set_root_password(self.box, "8.0.37", "new", "old")
        self.assertFalse(res["ok"])
        self.assertIn("Can't connect", res["message"])

    def test_set_root_password_exception_wrapped(self):
        def boom(*a, **k):
            raise ValueError("boom")
        mysqlsvc._run_sql = boom
        res = mysqlsvc.set_root_password(self.box, "8.0.37", "new", "old")
        self.assertFalse(res["ok"])
        self.assertIn("修改密码失败", res["message"])

    def test_run_sql_masks_password_in_logs(self):
        """回归：客户端命令日志必须掩码密码，明文不得进入日志。"""
        mysqlsvc._run = lambda cmd, **k: (True, "log-line")
        lines = []
        mysqlsvc._run_sql(self.box, "8.0.37", "SELECT 1;", "root",
                          "Sup3rSecret", log_cb=lines.append)
        joined = "\n".join(lines)
        self.assertNotIn("Sup3rSecret", joined)
        self.assertIn("-p****", joined)

    # ------------------------- 重置密码 ------------------------- #

    def test_reset_rejects_empty_new(self):
        res = mysqlsvc.reset_root_password(self.box, "8.0.37", "")
        self.assertFalse(res["ok"])
        self.assertIn("不能为空", res["message"])

    def test_reset_requires_initialized_datadir(self):
        self._shutil.rmtree(self.root / "data" / "mysql")
        res = mysqlsvc.reset_root_password(self.box, "8.0.37", "new")
        self.assertFalse(res["ok"])
        self.assertIn("尚未初始化", res["message"])

    def test_reset_blocked_when_datadir_occupied(self):
        mysqlsvc._service_exists = lambda name: True
        mysqlsvc._ensure_stopped = lambda *a, **k: False
        res = mysqlsvc.reset_root_password(self.box, "8.0.37", "new")
        self.assertFalse(res["ok"])
        self.assertIn("数据目录仍被占用", res["message"])
        # 未启动任何实例，init SQL 必须已清理
        self.assertFalse((self.root / "data" / "_devbox_reset.sql").exists())

    def test_reset_service_flow_single_instance(self):
        """已装服务：单实例流程 停->带 init-file 启动->验证->再停->恢复配置->再启动。"""
        events = []
        init_sql_seen = {}

        def fake_start(box, ver, log_cb=None):
            events.append("start")
            sql_path = self.root / "data" / "_devbox_reset.sql"
            if sql_path.exists():
                init_sql_seen["text"] = sql_path.read_text(encoding="utf-8")
            return {"ok": True, "message": ""}

        mysqlsvc._service_exists = lambda name: True
        mysqlsvc._ensure_stopped = lambda *a, **k: events.append("stop") or True
        mysqlsvc.start_service = fake_start
        mysqlsvc._wait_service_running = lambda name, timeout=30: True
        mysqlsvc._verify_password = (
            lambda box, ver, pwd, timeout=25: events.append("verify") or True
        )

        res = mysqlsvc.reset_root_password(self.box, "8.0.37", "n3w'p\\w")
        self.assertTrue(res["ok"], res["message"])
        # init SQL：ALTER USER + 单引号/反斜杠转义
        self.assertIn(
            "ALTER USER 'root'@'localhost' IDENTIFIED BY 'n3w\\'p\\\\w';",
            init_sql_seen.get("text", ""),
        )
        self.assertEqual(events, ["stop", "start", "verify", "stop", "start"])
        # 收尾：my.ini 不再含 init-file，临时 SQL 已删除
        self.assertNotIn(
            "init-file=",
            (self.root / "my.ini").read_bytes().decode(mysqlsvc._ini_encoding()),
        )
        self.assertFalse((self.root / "data" / "_devbox_reset.sql").exists())

    def test_reset_without_service_uses_temp_instance(self):
        """未装服务：回退临时实例改密，不起常驻服务。"""
        temp_calls = []

        def fake_temp(box, ver, mysqld, init_sql, new_pwd, log_cb=None):
            temp_calls.append((Path(mysqld).name, Path(init_sql).exists(), new_pwd))
            return True

        mysqlsvc._service_exists = lambda name: False
        mysqlsvc._ensure_stopped = lambda *a, **k: True
        mysqlsvc._apply_via_temp_instance = fake_temp
        mysqlsvc.start_service = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("未装服务不应启动常驻服务")
        )

        res = mysqlsvc.reset_root_password(self.box, "8.0.37", "Tmp@123")
        self.assertTrue(res["ok"], res["message"])
        self.assertEqual(temp_calls, [("mysqld.exe", True, "Tmp@123")])
        self.assertFalse((self.root / "data" / "_devbox_reset.sql").exists())

    def test_reset_failure_reports_error_log_tail(self):
        mysqlsvc._service_exists = lambda name: True
        mysqlsvc._ensure_stopped = lambda *a, **k: True
        mysqlsvc.start_service = lambda *a, **k: {"ok": True, "message": ""}
        mysqlsvc._wait_service_running = lambda *a, **k: True
        mysqlsvc._verify_password = lambda *a, **k: False
        mysqlsvc._tail_text = lambda path, max_chars=600: "err-detail"

        res = mysqlsvc.reset_root_password(self.box, "8.0.37", "Bad@123")
        self.assertFalse(res["ok"])
        self.assertIn("重置未成功", res["message"])
        self.assertIn("err-detail", res["message"])
        self.assertFalse((self.root / "data" / "_devbox_reset.sql").exists())

    def test_reset_cleans_my_ini_when_exception_midflow(self):
        """回归：改密中途异常也必须把 my.ini 恢复为无 init-file（否则 mysqld 起不来）。"""
        def boom(*a, **k):
            raise RuntimeError("start failed")

        mysqlsvc._service_exists = lambda name: True
        mysqlsvc._ensure_stopped = lambda *a, **k: True
        mysqlsvc.start_service = boom

        res = mysqlsvc.reset_root_password(self.box, "8.0.37", "new")
        self.assertFalse(res["ok"])
        self.assertNotIn(
            "init-file=",
            (self.root / "my.ini").read_bytes().decode(mysqlsvc._ini_encoding()),
        )
        self.assertFalse((self.root / "data" / "_devbox_reset.sql").exists())


class TestRedissvc(unittest.TestCase):
    """Redis 多实例纯逻辑：服务名/端口/受管 conf 读写/Provider 注册。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_redis_"))
        self.box = Box(self.tmp / "box.json")
        self.box.data["runtime_dir"] = str(self.tmp / "runtimes")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _register(self, ver):
        root = self.tmp / "runtimes" / "redis" / ver
        root.mkdir(parents=True, exist_ok=True)
        (root / "redis-server.exe").write_bytes(b"MZ")
        self.box.add_installed("redis", ver, str(root), "import")
        return root

    def test_service_name_and_port(self):
        from app import redissvc

        self.assertEqual(redissvc.service_name("5.0.14.1"), "Redis_5_0_14_1")
        self._register("5.0.14.1")
        self.assertEqual(redissvc.instance_port(self.box, "5.0.14.1"), 6379)
        self._register("4.0.14.3")
        # 排序后 4.0.14.3 在前 -> 6379；5.0.14.1 -> 6380
        self.assertEqual(redissvc.instance_port(self.box, "4.0.14.3"), 6379)
        self.assertEqual(redissvc.instance_port(self.box, "5.0.14.1"), 6380)

    def test_write_conf_and_read_back(self):
        from app import redissvc

        self._register("5.0.14.1")
        conf = redissvc.write_conf(
            self.box, "5.0.14.1", maxmemory_mb=512, password="s3cret"
        )
        text = conf.read_text(encoding="gbk")
        self.assertIn("port 6379", text)
        self.assertIn("maxmemory %d" % (512 * 1024 * 1024), text)
        self.assertIn("requirepass s3cret", text)
        self.assertEqual(redissvc.read_maxmemory_mb(self.box, "5.0.14.1"), 512)
        self.assertEqual(redissvc.read_password(self.box, "5.0.14.1"), "s3cret")
        # 仅覆盖内存时保留原密码（None 表示沿用）
        redissvc.write_conf(self.box, "5.0.14.1", maxmemory_mb=1024, password=None)
        self.assertEqual(redissvc.read_maxmemory_mb(self.box, "5.0.14.1"), 1024)
        self.assertEqual(redissvc.read_password(self.box, "5.0.14.1"), "s3cret")

    def test_write_conf_gbk_chinese_path(self):
        """回归：redis.conf 必须 GBK 写入，含中文路径能被正确解码（修复启动 logfile 乱码找不到路径）。"""
        import shutil
        from app import redissvc

        tmp = Path(tempfile.mkdtemp(prefix="devbox_redcn_"))
        try:
            box = Box(tmp / "box.json")
            root = tmp / "环境管理" / "runtimes" / "redis" / "3.2.100"
            root.mkdir(parents=True)
            (root / "redis-server.exe").write_bytes(b"MZ")
            box.add_installed("redis", "3.2.100", root, "import")
            box.data["runtime_dir"] = str(tmp / "环境管理" / "runtimes")
            conf = redissvc.write_conf(box, "3.2.100")
            raw = conf.read_bytes()
            # 按 GBK 解码得到正确中文路径
            text = raw.decode("gbk")
            self.assertIn("环境管理", text)
            self.assertIn(
                "logfile %s/redis-server.log" % str(root).replace("\\", "/"), text
            )
            # 整体不是合法 UTF-8（证明以 GBK 写入，修复 redis-server 读中文路径乱码）
            with self.assertRaises(UnicodeDecodeError):
                raw.decode("utf-8")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_install_service_reports_already_exists(self):
        from app import redissvc

        self._register("5.0.14.1")
        orig_run, orig_exists = redissvc._run, redissvc._service_exists
        try:
            redissvc._run = lambda *a, **k: (False, "")   # 安装命令失败且无控制台输出
            redissvc._service_exists = lambda name: True   # 但服务其实已存在
            res = redissvc.install_service(self.box, "5.0.14.1")
            self.assertTrue(res["ok"])
            self.assertIn("已存在", res["message"])
        finally:
            redissvc._run, redissvc._service_exists = orig_run, orig_exists

    def test_provider_registered_and_mirror_first(self):
        from app.providers import PROVIDERS, TOOL_ORDER

        self.assertIn("redis", PROVIDERS)
        self.assertIn("redis", TOOL_ORDER)
        urls = PROVIDERS["redis"].build_urls("5.0.14.1", "cn")
        self.assertTrue(urls)
        # 国内镜像优先：加速前缀在前，GitHub 官方直链兜底在末位
        self.assertTrue(urls[0].startswith("https://ghfast.top/https://github.com/"))
        self.assertIn("github.com/tporadowski", urls[-1])
        self.assertEqual(PROVIDERS["redis"].bin_sub, "")

    # ---------------- 社区 6.x+ Windows 构建（RedisService.exe） ----------------

    def _register_modern(self, ver):
        """登记一个带 RedisService.exe 的社区构建版本（模拟解压后的目录）。"""
        root = self._register(ver)
        (root / "RedisService.exe").write_bytes(b"MZ")
        return root

    def test_wrapper_detection_and_conf_encoding(self):
        from app import redissvc

        legacy = self._register("5.0.14.1")
        modern = self._register_modern("8.10.3")
        self.assertFalse(redissvc._uses_service_wrapper(legacy))
        self.assertTrue(redissvc._uses_service_wrapper(modern))
        self.assertEqual(redissvc._conf_encoding(self.box, "5.0.14.1"), "gbk")
        self.assertEqual(redissvc._conf_encoding(self.box, "8.10.3"), "utf-8")
        # 未登记的版本按移植版处理，不抛异常
        self.assertEqual(redissvc._conf_encoding(self.box, "9.9.9"), "gbk")

    def test_modern_build_conf_is_utf8_without_bom(self):
        """原生 Redis 按 UTF-8 读 conf；GBK 会让中文路径变乱码导致启动失败。"""
        from app import redissvc

        self._register_modern("8.10.3")
        conf = redissvc.write_conf(
            self.box, "8.10.3", maxmemory_mb=256, password="p#1"
        )
        raw = conf.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8")
        self.assertIn("maxmemory %d" % (256 * 1024 * 1024), text)
        self.assertIn("requirepass p#1", text)
        self.assertEqual(redissvc.read_maxmemory_mb(self.box, "8.10.3"), 256)
        self.assertEqual(redissvc.read_password(self.box, "8.10.3"), "p#1")

    def test_modern_install_uses_sc_create(self):
        from app import redissvc

        self._register_modern("8.10.3")
        calls = []
        orig_run = redissvc._run
        try:
            redissvc._run = lambda cmd, **k: (calls.append(cmd) or (True, ""))
            res = redissvc.install_service(self.box, "8.10.3")
        finally:
            redissvc._run = orig_run
        self.assertTrue(res["ok"])
        self.assertEqual(len(calls), 1)
        cmd = calls[0]
        # 社区构建 RedisService.exe 不认 install 子命令，必须 sc create 注册
        self.assertEqual(cmd[:3], ["sc", "create", "Redis_8_10_3"])
        binpath = cmd[cmd.index("binpath=") + 1]
        self.assertIn("RedisService.exe", binpath)
        self.assertIn("-c", binpath)
        # 绝不能把 --service-install 传给原生 redis-server（会另起一个前台实例）
        self.assertNotIn("--service-install", cmd)

    def test_modern_start_treats_already_running_as_success(self):
        """net start 在服务已在启动中会返回非 0（2182），需按真实状态判成功。"""
        from app import redissvc

        self._register_modern("8.10.3")
        orig_run, orig_state = redissvc._run, redissvc._service_state
        try:
            redissvc._run = lambda *a, **k: (
                False, "服务已经启动。\n请键入 NET HELPMSG 2182 以获得更多的帮助。"
            )
            redissvc._service_state = lambda name: 4
            res = redissvc.start_service(self.box, "8.10.3")
        finally:
            redissvc._run, redissvc._service_state = orig_run, orig_state
        self.assertTrue(res["ok"])
        self.assertIn("已启动", res["message"])

    def test_modern_stop_and_uninstall_use_net_and_sc_delete(self):
        from app import redissvc

        self._register_modern("8.10.3")
        calls = []
        orig = (redissvc._run, redissvc._service_exists, redissvc._wait_service_stopped)
        try:
            redissvc._run = lambda cmd, **k: (calls.append(cmd) or (True, ""))
            redissvc._service_exists = lambda name: True
            redissvc._wait_service_stopped = lambda *a, **k: True
            res_stop = redissvc.stop_service(self.box, "8.10.3")
            calls[:] = []
            res_un = redissvc.uninstall_service(self.box, "8.10.3")
        finally:
            redissvc._run, redissvc._service_exists, redissvc._wait_service_stopped = orig
        self.assertTrue(res_stop["ok"])
        self.assertTrue(res_un["ok"])
        joined = [" ".join(c) for c in calls]
        self.assertTrue(any(c.startswith("net stop") for c in joined), joined)
        # 包装器不认 uninstall 子命令，卸载走 sc delete
        self.assertTrue(any(c.startswith("sc delete") for c in joined), joined)
        self.assertFalse(any("--service-uninstall" in c for c in joined), joined)


class TestUninstall(unittest.TestCase):
    """卸载与残留清理：扫描残留、删目录/缓存/登记、system 来源不删目录。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_uninst_"))
        self.box = Box(self.tmp / "box.json")
        self.box.data["runtime_dir"] = str(self.tmp / "runtimes")
        self.box.data["cache_dir"] = str(self.tmp / "cache")
        Path(self.box.data["cache_dir"]).mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _register(self, ver, source="download", with_files=True):
        root = self.tmp / "runtimes" / "node" / ver
        root.mkdir(parents=True, exist_ok=True)
        if with_files:
            (root / "node.exe").write_bytes(b"MZ")
        self.box.add_installed("node", ver, str(root), source)
        return root

    def test_scan_residuals_lists_dir_cache_current(self):
        from app import uninstall

        root = self._register("1.2.3")
        (Path(self.box.data["cache_dir"]) / "node-v1.2.3-win-x64.zip").write_bytes(b"PK")
        self.box.set_current("node", "1.2.3")
        items, is_system = uninstall.scan_residuals(self.box, "node", "1.2.3")
        self.assertFalse(is_system)
        kinds = [k for k, _ in items]
        self.assertIn("版本安装目录", kinds)
        self.assertIn("下载缓存", kinds)
        self.assertIn("当前激活版本", kinds)

    def test_uninstall_removes_dir_cache_record_current(self):
        from app import uninstall

        root = self._register("1.2.3")
        zip_path = Path(self.box.data["cache_dir"]) / "node-v1.2.3-win-x64.zip"
        zip_path.write_bytes(b"PK")
        self.box.set_current("node", "1.2.3")

        result = uninstall.uninstall(self.box, "node", "1.2.3")
        self.assertTrue(result["ok"])
        self.assertTrue(result["was_current"])
        self.assertFalse(root.exists())          # 版本目录已删
        self.assertFalse(zip_path.exists())      # 缓存已删
        self.assertFalse((self.tmp / "runtimes" / "node").exists())  # 空的工具父目录已移除
        self.assertIsNone(self.box.find_installed("node", "1.2.3"))  # 登记已移除
        self.assertIsNone(self.box.current("node"))                  # 激活标记已清

    def test_uninstall_system_source_keeps_dir(self):
        from app import uninstall

        root = self._register("9.9.9", source="system")
        result = uninstall.uninstall(self.box, "node", "9.9.9")
        self.assertTrue(result["ok"])
        self.assertTrue(root.exists())           # system 来源绝不删系统目录
        self.assertIsNone(self.box.find_installed("node", "9.9.9"))


class TestEnvSync(unittest.TestCase):
    """sync_homes：有当前版本写 *_HOME；无当前版本仅清理 DevBox 受管的失效项，不碰用户自建。"""

    def setUp(self):
        from app import env
        self.env = env
        self.tmp = Path(tempfile.mkdtemp(prefix="devbox_env_"))
        self.box = Box(self.tmp / "box.json")
        self.box.data["runtime_dir"] = str(self.tmp / "runtimes")
        self._orig = (env._read, env.set_env, env.unset_env)

    def tearDown(self):
        import shutil
        env = self.env
        env._read, env.set_env, env.unset_env = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _patch(self, read_map):
        env = self.env
        self.unset_calls = []
        self.set_calls = []
        env._read = lambda name: read_map.get(name, "")
        env.set_env = lambda n, v: self.set_calls.append((n, v))
        env.unset_env = lambda n: self.unset_calls.append(n)

    def test_sets_home_for_current_version(self):
        root = self.tmp / "runtimes" / "java" / "17.0.2"
        root.mkdir(parents=True)
        self.box.add_installed("java", "17.0.2", root, "download")
        self.box.set_current("java", "17.0.2")
        self._patch({"JAVA_HOME": ""})
        self.env.sync_homes(self.box)
        self.assertIn(("JAVA_HOME", str(root)), self.set_calls)
        self.assertNotIn("JAVA_HOME", self.unset_calls)

    def test_removes_stale_devbox_home_when_no_current(self):
        # 无当前版本，但 JAVA_HOME 仍指向受管 runtime 下已删目录 -> 应清理
        stale = str(self.tmp / "runtimes" / "java" / "17.0.2")
        self._patch({"JAVA_HOME": stale})
        self.env.sync_homes(self.box)
        self.assertIn("JAVA_HOME", self.unset_calls)

    def test_keeps_user_owned_home_when_no_current(self):
        # 用户自建的 JAVA_HOME（不在受管 runtime 下）-> 绝不删除
        self._patch({"JAVA_HOME": r"C:\Custom\jdk"})
        self.env.sync_homes(self.box)
        self.assertNotIn("JAVA_HOME", self.unset_calls)


class TestGUISmoke(unittest.TestCase):
    """旧 tkinter 界面已由 PySide6 界面替换，GUI 冒烟迁移至 tests/test_ui.py。"""

    def test_legacy_tk_gui_removed(self):
        """旧 Tk 实现应已彻底移除，入口指向新 UI 包。"""
        import importlib.util

        spec = importlib.util.find_spec("app.gui")
        self.assertIsNone(spec, "app/gui.py 应已删除")

        spec_ui = importlib.util.find_spec("app.ui")
        self.assertIsNotNone(spec_ui, "app/ui 包应存在")

        # devbox 入口不再 import tkinter
        import devbox

        source = Path(devbox.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import tkinter", source)
        self.assertIn("app.ui", source)

    def test_ui_package_exports_entry(self):
        """新 UI 包对外暴露 run_gui 与 NOTICE_ATTR。"""
        from app.ui import NOTICE_ATTR, run_gui

        self.assertEqual(NOTICE_ATTR, "_devbox_startup_notice")
        self.assertTrue(callable(run_gui))


class TestEnsureAdmin(unittest.TestCase):
    """运行时 UAC 自提权逻辑（monkeypatch，不真正弹窗/退出）。"""

    def setUp(self):
        if sys.platform != "win32":
            self.skipTest("仅 Windows 平台测试 UAC 提权")
        import ctypes

        if not hasattr(ctypes, "windll"):
            self.skipTest("无 ctypes.windll，跳过")

    def test_no_relaunch_when_already_admin(self):
        """已具备管理员权限时，不应重启也不应退出。"""
        import devbox
        from unittest import mock

        with mock.patch.object(devbox, "_is_admin", return_value=True), \
                mock.patch.object(devbox.sys, "exit") as m_exit:
            devbox._ensure_admin()
            m_exit.assert_not_called()

    def test_relaunch_when_not_admin(self):
        """非管理员时，应以 runas 重启自身并退出当前进程。"""
        import ctypes
        import devbox
        from unittest import mock

        calls = {}

        def fake_shell_execute(*a, **k):
            calls["args"] = a
            return 42  # > 32 表示成功

        with mock.patch.object(devbox, "_is_admin", return_value=False), \
                mock.patch.object(
                    ctypes.windll.shell32, "ShellExecuteW", fake_shell_execute
                ), \
                mock.patch.object(devbox.sys, "exit") as m_exit:
            devbox._ensure_admin()
            self.assertEqual(calls["args"][1], "runas")
            m_exit.assert_called_once_with(0)

    def test_no_exit_when_user_declines_uac(self):
        """用户在 UAC 点「否」（ShellExecuteW <= 32）时不退出，退回普通权限继续运行。"""
        import ctypes
        import devbox
        from unittest import mock

        def fake_shell_execute(*a, **k):
            return 5  # <= 32 表示失败

        with mock.patch.object(devbox, "_is_admin", return_value=False), \
                mock.patch.object(
                    ctypes.windll.shell32, "ShellExecuteW", fake_shell_execute
                ), \
                mock.patch.object(devbox.sys, "exit") as m_exit:
            devbox._ensure_admin()
            m_exit.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
