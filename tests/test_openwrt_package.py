"""Native package contents, release discovery, and safe target setup."""
import importlib.util
import json
import gzip
import http.server
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("openwrt_package", ROOT / "scripts/openwrt_package.py")
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
vm_spec = importlib.util.spec_from_file_location("openwrt_vm", ROOT / "scripts/test-openwrt-package-vm.py")
vm = importlib.util.module_from_spec(vm_spec)
with mock.patch.dict(sys.modules, {"openwrt_package": p}):
    vm_spec.loader.exec_module(vm)
SH = shutil.which("sh") or str(Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/usr/bin/sh.exe")


class PackageTests(unittest.TestCase):
    def test_previous_package_is_the_highest_existing_published_revision(self):
        filename=p.PACKAGE+'_125-r3_openwrt-24.10_all.ipk'
        releases=[{'tag_name':'v125-r9','assets':[]},
                  {'tag_name':'v125-r8','draft':True,'assets':[{'name':filename}]},
                  {'tag_name':'v125-r7','prerelease':True,'assets':[{'name':filename}]},
                  {'tag_name':'v125-r3','assets':[{'name':filename}]},
                  {'tag_name':'v125-r2','assets':[]}]
        with mock.patch.object(p.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps(releases).encode())):
            self.assertEqual(p.previous_published_package('125','9','24.10','.ipk'),('v125-r3',filename))

    def test_r9_uses_immutable_v201_8_assets_for_all_package_series(self):
        for release, series, suffix in [
            ('23.05.6', '23.05', 'all.ipk'),
            ('24.10.8', '24.10', 'all.ipk'),
            ('25.12.6', '25.12', 'noarch.apk'),
        ]:
            with self.subTest(release=release):
                filename = f'{p.PACKAGE}_201-r8_openwrt-{series}_{suffix}'
                url = 'https://github.com/Blackorange0110/luci-app-owrt-remote/releases/download/v201-8/' + filename
                asset = {'name': filename, 'browser_download_url': url, 'digest': 'sha256:' + 'a' * 64, 'size': 83000}
                releases = [
                    {'tag_name': 'v201-r9', 'assets': [{'name': filename.replace('-r8_', '-r9_')}]},
                    {'tag_name': 'v201-r7', 'assets': [{'name': filename.replace('-r8_', '-r7_')}]},
                    {'tag_name': 'v201-8', 'assets': [asset]},
                ]
                replies = [io.BytesIO(json.dumps(x).encode()) for x in [releases, {'assets': [asset]}]]
                extension = Path(filename).suffix
                output = self.root / filename
                with mock.patch.object(p, 'versions', return_value=('201', '9')), \
                        mock.patch.object(p.urllib.request, 'urlopen', side_effect=replies) as request, \
                        mock.patch.object(p, 'download') as download:
                    self.assertEqual(vm.upgrade_baseline(release, extension, output), (f'published release v201-8 ({filename})', 'a' * 64))
                self.assertTrue(request.call_args.args[0].full_url.endswith('/releases/tags/v201-8'))
                download.assert_called_once_with(url, output, 'a' * 64)

    def test_legacy_baseline_does_not_relax_tag_or_digest_validation(self):
        filename = f'{p.PACKAGE}_201-r8_openwrt-25.12_noarch.apk'
        for invalid in ('v201-08', 'v201-9', 'v201-r0', 'v201-8/../v201-r9'):
            with self.subTest(invalid=invalid), mock.patch.object(p.urllib.request, 'urlopen') as request:
                with self.assertRaisesRegex(ValueError, 'invalid previous release identifier'):
                    p.release_asset(invalid, filename)
                request.assert_not_called()
        url = 'https://github.com/Blackorange0110/luci-app-owrt-remote/releases/download/v201-8/' + filename
        asset = {'name': filename, 'browser_download_url': url, 'digest': 'sha256:bad', 'size': 83000}
        with mock.patch.object(p.urllib.request, 'urlopen',
                               return_value=io.BytesIO(json.dumps({'assets': [asset]}).encode())):
            with self.assertRaisesRegex(ValueError, 'no official SHA256'):
                p.release_asset('v201-8', filename)

    def test_missing_predecessor_cannot_silently_skip_upgrade_validation(self):
        with mock.patch.object(p.urllib.request,'urlopen',return_value=io.BytesIO(b'[]')):
            with self.assertRaisesRegex(ValueError,'No published predecessor'):
                p.previous_published_package('125','9','24.10','.ipk')

    def test_tagged_baseline_only_for_v201_8_when_published_predecessor_is_absent(self):
        target = self.root / "previous-release.ipk"
        with mock.patch.object(p, "versions", return_value=("201", "8")), \
                mock.patch.object(p, "previous_published_package",
                                  side_effect=p.NoPublishedPredecessor("no older package")), \
                mock.patch.object(vm, "build_v201_7_baseline", return_value=("v201-7", "a" * 64)) as build:
            self.assertEqual(vm.upgrade_baseline("24.10.8", ".ipk", target), ("v201-7", "a" * 64))
            build.assert_called_once_with("24.10.8", ".ipk", target)
        for version, reason in [(("201", "9"), p.NoPublishedPredecessor("no older package")),
                                (("201", "8"), ValueError("invalid Release list"))]:
            with mock.patch.object(p, "versions", return_value=version), \
                    mock.patch.object(p, "previous_published_package", side_effect=reason), \
                    mock.patch.object(vm, "build_v201_7_baseline") as build:
                with self.assertRaises(type(reason)):
                    vm.upgrade_baseline("24.10.8", ".ipk", target)
                build.assert_not_called()

    def test_published_baseline_remains_preferred_and_requires_integrity(self):
        target = self.root / "previous-release.apk"
        with mock.patch.object(p, "versions", return_value=("201", "8")), \
                mock.patch.object(p, "previous_published_package", return_value=("v201-r4", "older.apk")), \
                mock.patch.object(p, "release_asset", return_value=("https://example.test/older.apk", "a" * 64)), \
                mock.patch.object(p, "download", side_effect=ValueError("SDK SHA256 mismatch")) as download, \
                mock.patch.object(vm, "build_v201_7_baseline") as build:
            with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
                vm.upgrade_baseline("25.12.6", ".apk", target)
            download.assert_called_once_with("https://example.test/older.apk", target, "a" * 64)
            build.assert_not_called()

    def test_vm_uses_official_archive_only_for_the_three_affected_release_feeds(self):
        for release, config, update in [
            ("23.05.6", "/etc/opkg/distfeeds.conf", "opkg update"),
            ("24.10.8", "/etc/opkg/distfeeds.conf", "opkg update"),
            ("25.12.6", "/etc/apk/repositories.d/distfeeds.list", "apk update"),
        ]:
            with self.subTest(release=release):
                remote = mock.Mock()
                vm.update_vm_feeds(remote, release, update.startswith("apk"))
                self.assertEqual(remote.call_count, 2)
                edit = remote.call_args_list[0].args[0]
                self.assertIn(config, edit)
                self.assertIn(p.DOWNLOADS + release + "/", edit)
                self.assertIn(p.ARCHIVE_DOWNLOADS + release + "/", edit)
                self.assertNotIn("check_signature", edit)
                self.assertNotIn("--allow-untrusted", edit)
                self.assertEqual(remote.call_args_list[1], mock.call(update, timeout=300))

    def test_vm_keeps_normal_update_and_fails_if_native_verification_fails(self):
        class FailedVerification(Exception):
            pass

        for release, expected_calls in [("23.05.6", 2), ("23.05.7", 1)]:
            remote = mock.Mock(side_effect=[None] * (expected_calls - 1) + [FailedVerification()])
            with self.assertRaises(FailedVerification):
                vm.update_vm_feeds(remote, release, False)
            self.assertEqual(remote.call_count, expected_calls)
            self.assertEqual(remote.call_args, mock.call("opkg update", timeout=300))

    def test_tagged_baseline_rejects_moved_tag_before_build(self):
        with mock.patch.object(vm.subprocess, "run") as run, \
                mock.patch.object(vm.subprocess, "check_output", return_value="b" * 40):
            with self.assertRaisesRegex(ValueError, "pinned commit"):
                vm.build_v201_7_baseline("24.10.8", ".ipk", self.root / "previous-release.ipk")
            run.assert_called_once_with(["git", "fetch", "--no-tags", "origin", "refs/tags/v201-7"],
                                        cwd=p.ROOT, check=True)

    def test_first_new_version_upgrades_from_previous_published_version(self):
        old=p.PACKAGE+'_125-r9_openwrt-24.10_all.ipk'
        releases=[{'tag_name':'v126-r10','assets':[]},
                  {'tag_name':'v127','assets':[{'name':p.PACKAGE+'_127-r1_openwrt-24.10_all.ipk'}]},
                  {'tag_name':'v125-r9','assets':[{'name':old}]},
                  {'tag_name':'v124-r99','assets':[{'name':p.PACKAGE+'_124-r99_openwrt-24.10_all.ipk'}]}]
        with mock.patch.object(p.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps(releases).encode())):
            self.assertEqual(p.previous_published_package('126','10','24.10','.ipk'),('v125-r9',old))

    def test_reuse_requires_own_repository_and_every_successful_sdk_job(self):
        repo={'full_name':'Blackorange0110/luci-app-owrt-remote'}
        run={'repository':repo,'head_repository':repo,'path':'.github/workflows/openwrt-packages.yml','status':'completed','head_sha':'a'*40}
        builds=[{'version':'24.10.8','id':'x86_64'}]
        jobs=[{'name':'SDK 24.10.8 / x86_64','conclusion':'success'}]
        self.assertEqual(p.verify_build_run(run,jobs,builds),'a'*40)
        for invalid in [[],[{**jobs[0],'conclusion':'failure'}],jobs*2]:
            with self.assertRaises(ValueError):p.verify_build_run(run,invalid,builds)
        with self.assertRaises(ValueError):p.verify_build_run({**run,'head_repository':{'full_name':'other/fork'}},jobs,builds)

    def test_transient_sdk_metadata_error_retries_the_same_source(self):
        url='https://downloads.openwrt.org/releases/'
        error=p.urllib.error.HTTPError(url,503,'Backend unavailable',{},None)
        with mock.patch.object(p.urllib.request,'urlopen',side_effect=[error,io.BytesIO(b'index')]) as request, \
                mock.patch.object(p.time,'sleep'):
            self.assertEqual(p.get_text(url),'index')
        self.assertEqual(request.call_count,2)
        self.assertTrue(all(call.args[0].full_url==url for call in request.call_args_list))

    def test_permanent_sdk_metadata_error_is_not_retried(self):
        url='https://downloads.openwrt.org/releases/'
        error=p.urllib.error.HTTPError(url,404,'Not Found',{},None)
        with mock.patch.object(p.urllib.request,'urlopen',side_effect=error) as request, \
                mock.patch.object(p.time,'sleep') as wait:
            with self.assertRaises(p.urllib.error.HTTPError):p.get_text(url)
        self.assertEqual(request.call_count,1);wait.assert_not_called()

    def test_unavailable_sums_uses_exact_official_index_sdk_digest(self):
        base='https://downloads.openwrt.org/releases/23.05.6/targets/mvebu/cortexa53/'
        name='openwrt-sdk-23.05.6-mvebu-cortexa53_gcc-12.3.0_musl.Linux-x86_64.tar.xz'
        digest='a'*64
        index=f'<tr><td><a href="{name}">{name}</a></td><td class="sh">{digest}</td></tr>'
        error=p.urllib.error.HTTPError(base+'sha256sums',503,'Backend unavailable',{},None)
        with mock.patch.object(p,'get_text',side_effect=[index,error]):
            self.assertEqual(p.sdk_metadata(base),(name,digest))
        with mock.patch.object(p,'get_text',side_effect=[index+index.replace(digest,'b'*64),error]):
            with self.assertRaisesRegex(ValueError,'ambiguous'):p.sdk_metadata(base)
        with mock.patch.object(p,'get_text',side_effect=[index.replace(digest,'-'),error]):
            with self.assertRaisesRegex(ValueError,'missing'):p.sdk_metadata(base)

    def test_bad_checksum_file_does_not_fall_back_to_index(self):
        index='<a href="openwrt-sdk-test.Linux-x86_64.tar.xz">SDK</a>'
        with mock.patch.object(p,'get_text',side_effect=[index,'invalid checksum file']):
            with self.assertRaises(ValueError):p.sdk_metadata('https://downloads.openwrt.org/releases/')

    def test_missing_primary_metadata_uses_official_archive_for_same_target(self):
        target = "25.12.6/targets/x86/generic/"
        primary, archive = p.DOWNLOADS + target, p.ARCHIVE_DOWNLOADS + target
        name = "openwrt-sdk-test.Linux-x86_64.tar.zst"
        digest = "a" * 64
        index = f'<a href="{name}">SDK</a>'
        for unavailable in (TimeoutError("timeout"),
                            p.urllib.error.HTTPError(primary, 503, "unavailable", {}, None),
                            "<html>incomplete index</html>"):
            with self.subTest(unavailable=unavailable), mock.patch.object(
                p, "get_text", side_effect=[unavailable, index, f"{digest} *{name}"]
            ) as get:
                self.assertEqual(p.sdk_source(target), (name, digest, (archive,)))
                self.assertEqual(get.mock_calls, [mock.call(primary), mock.call(archive),
                                                  mock.call(archive + "sha256sums")])

    def test_ambiguous_primary_metadata_never_defers_to_archive(self):
        target = "25.12.6/targets/x86/generic/"
        name = "openwrt-sdk-test.Linux-x86_64.tar.zst"
        index = f'<a href="{name}">SDK</a>'
        sums = ("a" * 64) + f" *{name}\n" + ("b" * 64) + f" *{name}\n"
        with mock.patch.object(p, "get_text", side_effect=[index, sums]) as get:
            with self.assertRaisesRegex(ValueError, "ambiguous SHA256"):
                p.sdk_source(target)
            self.assertEqual(get.call_count, 2)

    def test_archive_download_uses_primary_digest_and_rejects_bad_bytes(self):
        name = "sdk.tar.zst"
        contents = b"example SDK bytes"
        expected = p.hashlib.sha256(contents).hexdigest()
        bases = (p.DOWNLOADS, p.ARCHIVE_DOWNLOADS)
        destination = self.root / name
        for arc_bytes in (b"incorrect SDK", contents):
            for failure in ("timeout", "503", "incomplete"):
                with self.subTest(archive=arc_bytes, failure=failure):
                    def open_url(request, **kwargs):
                        if request.full_url == p.ARCHIVE_DOWNLOADS + name:
                            # Failed partial content from the primary is not carried to the mirror.
                            self.assertIsNone(request.get_header("Range"))
                            return io.BytesIO(arc_bytes)
                        if failure == "timeout":
                            raise TimeoutError("primary timed out")
                        if failure == "503":
                            raise p.urllib.error.HTTPError(request.full_url, 503, "unavailable", {}, None)
                        response = io.BytesIO(b"short")
                        response.headers = {"Content-Length": "50"}
                        return response

                    with mock.patch.object(p.urllib.request, "urlopen", side_effect=open_url) as network, \
                            mock.patch.object(p.time, "sleep"):
                        if arc_bytes != contents:
                            with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
                                p.download_sdk(bases, name, destination, expected)
                            self.assertFalse(destination.exists())
                        else:
                            url = p.download_sdk(bases, name, destination, expected)
                            self.assertEqual(url, p.ARCHIVE_DOWNLOADS + name)
                            self.assertEqual(destination.read_bytes(), contents)
                            destination.unlink()
                        urls = [call.args[0].full_url for call in network.call_args_list]
                        self.assertEqual(urls[:3], [p.DOWNLOADS + name] * 3)
                        self.assertLessEqual(len(urls), 6)
                    self.assertFalse(destination.with_name(name + ".partial").exists())

    def test_corrupt_primary_sdk_does_not_attempt_archive(self):
        name = "sdk.tar.zst"
        destination = self.root / name
        with mock.patch.object(p.urllib.request, "urlopen",
                               side_effect=lambda *a, **k: io.BytesIO(b"invalid")) as network, \
                mock.patch.object(p.time, "sleep"):
            with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
                p.download_sdk((p.DOWNLOADS, p.ARCHIVE_DOWNLOADS), name, destination, "a" * 64)
        self.assertEqual([call.args[0].full_url for call in network.call_args_list], [p.DOWNLOADS + name] * 3)
        self.assertFalse(destination.exists())

    @unittest.skipUnless(sys.platform == "linux", "the SDK build requires Linux")
    def test_build_writes_verified_sdk_url_and_sums_to_release_report(self):
        target = "24.10.8/targets/x86/generic/"
        bases = (p.DOWNLOADS + target, p.ARCHIVE_DOWNLOADS + target)
        name = "openwrt-sdk-test.Linux-x86_64.tar.zst"
        sdk_digest = "a" * 64
        package_digest = "b" * 64
        args = p.argparse.Namespace(release="24.10.8", target="x86", subtarget="generic",
                                    arch="x86", output=str(self.root), jobs=1,
                                    signing_key=None, upgrade_fixture=False)

        def tool_run(command, **kwargs):
            if command[0] == "tar":
                folder = Path(command[-1]) / "openwrt-sdk-fixture/bin/packages"
                folder.mkdir(parents=True)
                (folder / f"{p.PACKAGE}_201-r8_all.ipk").write_bytes(b"fixture package")

        with mock.patch.object(p, "sdk_source", return_value=(name, sdk_digest, bases)), \
                mock.patch.object(p, "download_sdk", return_value=bases[1] + name) as download, \
                mock.patch.object(p.subprocess, "run", side_effect=tool_run), \
                mock.patch.object(p, "prepare"), \
                mock.patch.object(p, "verify_package", return_value={"sha256": package_digest}):
            p.build(args)

        report = json.loads((self.root / "report-24.10-x86.json").read_text())
        self.assertEqual(report["sdk"], {"url": bases[1] + name, "sha256": sdk_digest})
        self.assertEqual(download.call_args.args[3], sdk_digest)
        asset = report["package_asset"]["file"]
        self.assertEqual((self.root / asset).read_bytes(), b"fixture package")
        self.assertEqual((self.root / "SHA256SUMS").read_text(), f"{package_digest}  {asset}\n")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="owrt-package-tests-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = dict(os.environ)
        if os.name == "nt":
            self.env["PATH"] = str(Path(SH).parent) + os.pathsep + self.env["PATH"]

    def test_prepared_sdk_package_is_self_contained_and_same_overlay(self):
        directory = p.prepare(self.root / "staging")
        for name, (data, mode) in p.payload().items():
            path = directory / "root" / name
            self.assertEqual(path.read_bytes(), data, name)
            self.assertNotIn(b"\r\n", data, name)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, mode, name)
        self.assertEqual((directory / "Makefile").read_bytes(), (p.RECIPE / "Makefile").read_bytes())
        self.assertFalse((directory / "root/etc/owrt-remote/web.key").exists())

    def test_staging_never_deletes_nonempty_directory(self):
        keep = self.root / "keep"
        keep.write_text("do not delete")
        with self.assertRaises(ValueError):
            p.prepare(self.root)
        self.assertEqual(keep.read_text(), "do not delete")

    def test_local_ipk_is_native_and_contains_valid_payload_and_dependencies(self):
        deps = p.dependencies()
        for core_dep in ('luci-base', 'rpcd-mod-file', 'uhttpd', 'jsonfilter', 'curl', 'ca-bundle', 'openssl-util', 'flock', 'coreutils-timeout'):
            self.assertIn(core_dep, deps)
        for heavy_dep in ('etherwake', 'coreutils-base64', 'coreutils-stat', 'coreutils-sha256sum'):
            self.assertNotIn(heavy_dep, deps)
        package = p.pack_ipk(self.root / "test.ipk")
        result = p.verify_package(package)
        self.assertTrue(result["verified"])
        self.assertGreater(result["bytes"], 10000)
        with tarfile.open(package, "r:gz") as outer:
            inner = outer.extractfile("./data.tar.gz").read()
        with tarfile.open(fileobj=io.BytesIO(inner), mode="r:gz") as archive:
            # opkg does not create arbitrary missing parent directories when
            # extracting a file; a package needs explicit directory entries.
            self.assertTrue(archive.getmember("./usr/lib/owrt-remote").isdir())
        content = p.ipk_contents(package)
        self.assertEqual(content["data"]["etc/config/owrtremote"][1:], (0o600, 0, 0))
        for name in p.EXECUTABLES:
            self.assertEqual(content["data"][name][1], 0o755, name)
        self.assertIn(b"package.sh configure", content["control"]["postinst-pkg"][0])

    def test_package_bytes_are_reproducible(self):
        self.assertEqual(p.pack_ipk(self.root / "one.ipk").read_bytes(), p.pack_ipk(self.root / "two.ipk").read_bytes())

    def test_package_rejects_missing_files_or_changed_modes(self):
        files = {name: (data, mode, 0, 0) for name, (data, mode) in p.payload().items()}
        files.pop("usr/sbin/owrt-remote")
        with self.assertRaisesRegex(ValueError, "missing"):
            p.validate_payload(files)
        files["usr/sbin/owrt-remote"] = (b"bad replacement", 0o644, 0, 0)
        with self.assertRaisesRegex(ValueError, "mismatch"):
            p.validate_payload(files)

    def test_source_version_matches_router_titles(self):
        version, release = p.versions()
        for name in ("www/cgi-bin/owrt-remote", "www/luci-static/resources/view/owrt_remote.js"):
            text = (ROOT / "files" / name).read_text(encoding="utf-8")
            self.assertIn("OWRT Hub v" + version, text)
        menu = json.loads((ROOT / 'files/usr/share/luci/menu.d/luci-app-owrt-remote.json').read_text(encoding='utf-8'))
        self.assertEqual(menu['admin/services/owrt-remote']['title'], 'OWRT Hub')
        hub_source = (ROOT / 'vps/owrt-remote-hub.py').read_text(encoding='utf-8')
        self.assertEqual(re.search(r'^HUB_PACKAGE_RELEASE = ([0-9]+)$', hub_source, re.M)[1], release)
        self.assertEqual(re.search(r'appBannerVersion[^>]*>v([0-9]+)', hub_source)[1], version)

    def test_package_revision_has_its_own_tag_without_renaming_the_panel(self):
        for values, expected in [(('122','1'),'v122'), (('122','2'),'v122-r2'), (('123','1'),'v123')]:
            with self.subTest(values=values), mock.patch.object(p,'versions',return_value=values):
                self.assertEqual(p.release_tag(), expected)

    def test_previous_package_uses_official_api_digest_without_checksum_asset(self):
        filename = 'luci-app-owrt-remote_122-r1_openwrt-25.12_noarch.apk'
        url = 'https://github.com/Blackorange0110/luci-app-owrt-remote/releases/download/v122/' + filename
        asset = {'name':filename,'browser_download_url':url,'digest':'sha256:'+'a'*64,'size':83000}
        data = p.json.dumps({'assets':[asset]}).encode()
        with mock.patch.object(p.urllib.request,'urlopen',return_value=io.BytesIO(data)):
            self.assertEqual(p.release_asset('v122',filename),(url,'a'*64))
        for change in ({'digest':None},{'browser_download_url':'https://other.example/package.apk'}):
            invalid = dict(asset,**change)
            with mock.patch.object(p.urllib.request,'urlopen',return_value=io.BytesIO(p.json.dumps({'assets':[invalid]}).encode())):
                with self.assertRaises(ValueError):p.release_asset('v122',filename)

    def test_package_scripts_defer_procd_lifecycle_to_openwrt_for_apk_and_ipk(self):
        script = p.package_hook("postinst")
        self.assertNotIn("configure ]", script)
        self.assertIn("IPKG_INSTROOT", script)
        self.assertNotIn("/etc/init.d/owrt-remote restart", script)
        for script in p.native_wrappers().values():
            result = subprocess.run([SH, "-n"], input=script, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def target_setup(self, existing=False, rpcd_fails=False):
        target = self.root / "target"
        target.mkdir()
        for folder in ("etc/config", "etc/owrt-remote", "etc/init.d", "tmp/luci-modulecache", "usr/lib/owrt-remote"):
            (target / folder).mkdir(parents=True, exist_ok=True)
        config = target / "etc/config/owrtremote"
        config.write_text("config remote 'main'\n option router_name 'Keep name'\n option hub_token 'test-secret'\n")
        key = target / "etc/owrt-remote/web.key"
        if existing:
            key.write_text("existing-private-key\n")
        rpcd = target / "etc/init.d/rpcd"
        rpcd.write_text("#!/bin/sh\nexit " + ("9" if rpcd_fails else "0") + "\n", newline="\n")
        rpcd.chmod(0o755)
        (target / "usr/lib/owrt-remote/retire-logs.sh").write_bytes((p.ROOT / "files/usr/lib/owrt-remote/retire-logs.sh").read_bytes())
        helper = (p.RECIPE / "root/usr/lib/owrt-remote/package.sh").read_text()
        # Redirect target paths in the harness. The production hook never
        # honors arbitrary ROOT/host variables supplied to a package manager.
        # One pass is essential on Linux: a temporary target itself starts
        # with /tmp/, so sequential replacements would rewrite inserted paths.
        helper = re.sub(r"/(?:etc|tmp|usr)/", lambda match: target.as_posix() + match.group(0), helper)
        result = subprocess.run([SH, "-s", "--", "configure"], input=helper, capture_output=True, text=True, env={**self.env,"OWRT_REMOTE_RETIRE_ROOT":("/"+target.drive[0].lower()+target.as_posix()[2:] if os.name=="nt" else target.as_posix())})
        return result, key, config

    def test_target_setup_creates_private_key_and_preserves_uci(self):
        result, key, config = self.target_setup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(key.read_text(), r"^[0-9a-f]{64}\n$")
        self.assertIn("test-secret", config.read_text())
        self.assertNotIn("test-secret", result.stdout + result.stderr)
        self.assertNotIn(key.read_text().strip(), result.stdout + result.stderr)

    def test_target_setup_keeps_existing_panel_key(self):
        result, key, _ = self.target_setup(existing=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(key.read_text(), "existing-private-key\n")

    def test_target_setup_reports_rpcd_failure(self):
        result, _, _ = self.target_setup(rpcd_fails=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rpcd reload failed", result.stderr)

    def test_sdk_discovery_handles_xz_and_zstd_without_guessed_filename(self):
        for ext in ("xz", "zst"):
            name = f"openwrt-sdk-24.10.8-x86-64_gcc-13.3.0_musl.Linux-x86_64.tar.{ext}"
            self.assertEqual(p.sdk_name(f'<a href="{name}">SDK</a>'), name)
        with self.assertRaises(ValueError):
            p.sdk_name('<a href="../../malicious.tar.zst">wrong</a>')

    def test_checksum_requires_exact_sdk_and_valid_digest(self):
        digest = "a" * 64
        self.assertEqual(p.checksum(digest + " *sdk.tar.xz\n", "sdk.tar.xz"), digest)
        for text in ("bad *sdk.tar.xz\n", digest + " *other-sdk.tar.xz\n", ""):
            with self.assertRaises(ValueError):
                p.checksum(text, "sdk.tar.xz")

    def test_latest_release_is_numeric_and_ignores_prereleases(self):
        html = ''.join(f'<a href="{v}/">link</a>' for v in ("24.10.9", "24.10.10", "24.10.11-rc1", "25.12.6"))
        self.assertEqual(p.latest_release("24.10", html), "24.10.10")

    def test_matrix_has_all_requested_architectures_and_one_publication_per_series(self):
        builds = p.matrix(baseline=True)["include"]
        self.assertEqual(len(builds), 30)
        self.assertEqual(sum(bool(x.get("publish")) for x in builds), 3)
        self.assertEqual({x["format"] for x in builds}, {"ipk", "apk"})
        self.assertTrue({"mips64", "mipsel_24kc", "aarch64_generic", "x86_64"} <= {x["id"] for x in builds})

    def test_corrupt_sdk_download_never_replaces_existing_cache(self):
        destination = self.root / "sdk.tar.xz"
        destination.write_bytes(b"previous download")
        with mock.patch.object(p.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(b"corrupt")), mock.patch.object(p.time, "sleep"):
            with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
                p.download("https://downloads.openwrt.org/example", destination, "a" * 64)
        self.assertEqual(destination.read_bytes(), b"previous download")
        self.assertFalse(destination.with_name(destination.name + ".partial").exists())

    def test_verified_sdk_cache_needs_no_network(self):
        destination = self.root / "sdk.tar.xz"
        destination.write_bytes(b"verified SDK archive")
        with mock.patch.object(p.urllib.request, "urlopen") as network:
            p.download("https://downloads.openwrt.org/example", destination, p.sha256(destination))
        network.assert_not_called()

    def test_invalid_sdk_cache_is_replaced_only_by_verified_download(self):
        destination = self.root / "sdk.tar.xz"
        destination.write_bytes(b"invalid cache")
        expected = self.root / "expected.tar.xz"
        expected.write_bytes(b"verified SDK archive")
        with mock.patch.object(p.urllib.request, "urlopen", return_value=io.BytesIO(expected.read_bytes())) as network:
            p.download("https://downloads.openwrt.org/example", destination, p.sha256(expected))
        network.assert_called_once()
        self.assertEqual(destination.read_bytes(), expected.read_bytes())
        self.assertFalse(destination.with_name(destination.name + ".partial").exists())

    def test_interrupted_sdk_download_resumes_only_with_matching_content_range(self):
        class Interrupted(io.BytesIO):
            status = 200
            headers = {"Content-Length": "12"}

            def read(self, size=-1):
                data = super().read(size)
                if not data:
                    raise TimeoutError("network interrupted")
                return data

        class Remaining(io.BytesIO):
            status = 206
            headers = {"Content-Range": "bytes 5-11/12"}

        destination = self.root / "sdk.tar.xz"
        destination.write_bytes(b"working old archive")
        expected = self.root / "expected"
        expected.write_bytes(b"first second")
        seen = []

        def network(request, **kwargs):
            self.assertEqual(destination.read_bytes(), b"working old archive")
            seen.append(request.get_header("Range"))
            return Interrupted(b"first") if len(seen) == 1 else Remaining(b" second")

        with mock.patch.object(p.urllib.request, "urlopen", side_effect=network), mock.patch.object(p.time, "sleep"):
            p.download("https://downloads.openwrt.org/example", destination, p.sha256(expected))
        self.assertEqual(seen, [None, "bytes=5-"])
        self.assertEqual(destination.read_bytes(), expected.read_bytes())

    def test_download_ignoring_range_restarts_without_appending(self):
        destination = self.root / "sdk.tar.xz"
        destination.with_name(destination.name + ".partial").write_bytes(b"first")
        expected = self.root / "expected"
        expected.write_bytes(b"first second")
        with mock.patch.object(p.urllib.request, "urlopen", return_value=io.BytesIO(expected.read_bytes())) as network:
            p.download("https://downloads.openwrt.org/example", destination, p.sha256(expected))
        self.assertEqual(network.call_args.args[0].get_header("Range"), "bytes=5-")
        self.assertEqual(destination.read_bytes(), expected.read_bytes())

    def test_download_rejects_mismatched_range_without_replacing_working_file(self):
        class WrongRange(io.BytesIO):
            status = 206
            headers = {"Content-Range": "bytes 4-11/12"}

        destination = self.root / "sdk.tar.xz"
        destination.write_bytes(b"working old archive")
        destination.with_name(destination.name + ".partial").write_bytes(b"first")
        with mock.patch.object(p.urllib.request, "urlopen", side_effect=lambda *a, **k: WrongRange(b" second")), mock.patch.object(p.time, "sleep"):
            with self.assertRaises(ValueError):
                p.download("https://downloads.openwrt.org/example", destination, "a" * 64)
        self.assertEqual(destination.read_bytes(), b"working old archive")
        self.assertFalse(destination.with_name(destination.name + ".partial").exists())

    def test_sdk_download_recovers_after_real_http_connection_closes_early(self):
        body = b"first second"
        destination, expected = self.root / "sdk.tar.xz", self.root / "expected"
        destination.write_bytes(b"working old archive")
        expected.write_bytes(body)
        requests, working_copies = [], []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                requests.append(self.headers.get("Range"))
                working_copies.append(destination.read_bytes())
                if len(requests) == 1:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body[:5])
                    self.close_connection = True
                else:
                    self.send_response(206)
                    self.send_header("Content-Range", "bytes 5-11/12")
                    self.send_header("Content-Length", "7")
                    self.end_headers()
                    self.wfile.write(body[5:])

        with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with mock.patch.object(p.time, "sleep"):
                    p.download(f"http://127.0.0.1:{server.server_port}/sdk.tar.xz", destination, p.sha256(expected))
            finally:
                server.shutdown()
                worker.join(timeout=5)
        self.assertEqual(requests, [None, "bytes=5-"])
        self.assertEqual(working_copies, [b"working old archive"] * 2)
        self.assertEqual(destination.read_bytes(), body)

    def test_openwrt_disk_image_accepts_fwtool_footer_and_rejects_truncation(self):
        source, destination = self.root / "image.gz", self.root / "image.raw"
        body = b"OpenWrt disk sectors" * 10000
        source.write_bytes(gzip.compress(body) + b'# fwtool image metadata')
        p.unpack_image(source, destination)
        self.assertEqual(destination.read_bytes(), body)
        source.write_bytes(gzip.compress(body)[:-5])
        with self.assertRaisesRegex(ValueError, "truncated"):
            p.unpack_image(source, destination)


if __name__ == "__main__":
    unittest.main()
