import importlib.util
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = os.environ.get("TEST_SHELL", "sh")
BASH = os.environ.get("TEST_BASH", "bash")
spec = importlib.util.spec_from_file_location("verify_images", ROOT / "scripts/verify-images.py")
images = importlib.util.module_from_spec(spec)
spec.loader.exec_module(images)

MAC_STUBS = r'''
mtd_get_mac_ascii() {
    printf "%s\n" "$1" >> "$CALL_LOG"
    case "$1" in
        pdt_data_1) printf "%s" "${PDT_MAC-}"; return "${PDT_RC-0}" ;;
        Factory) printf "%s" "${FACTORY_MAC-}"; return "${FACTORY_RC-0}" ;;
    esac
}
fw_printenv() {
    printf "u-boot-env\n" >> "$CALL_LOG"
    printf "%s" "${ENV_MAC-}"
    return "${ENV_RC-0}"
}
logger() { :; }
. "$NX_MAC_HELPER"
'''


class MacTests(unittest.TestCase):
    def lookup(self, **values):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "calls"
            env = dict(os.environ, NX_MAC_HELPER=(ROOT / "scripts/nx30pro-mac.sh").as_posix(),
                       CALL_LOG=log.as_posix(), **values)
            result = subprocess.run([SHELL, "-c", MAC_STUBS + "nx30pro_get_mac"],
                                    env=env, capture_output=True, text=True, encoding="utf-8")
            calls = log.read_text().splitlines()
        return result, calls

    def test_empty_success_continues_to_factory(self):
        result, calls = self.lookup(FACTORY_MAC="02:11:22:33:44:55")
        self.assertEqual((result.returncode, result.stdout), (0, "02:11:22:33:44:55\n"))
        self.assertEqual(calls, ["pdt_data_1", "Factory"])

    def test_original_mac_takes_priority_and_normalizes_case(self):
        result, calls = self.lookup(PDT_MAC="A0:B1:C2:D3:E4:F5", FACTORY_MAC="02:11:22:33:44:55")
        self.assertEqual(result.stdout, "a0:b1:c2:d3:e4:f5\n")
        self.assertEqual(calls, ["pdt_data_1"])

    def test_invalid_factory_continues_to_environment(self):
        result, calls = self.lookup(FACTORY_MAC="garbage", ENV_MAC="02:11:22:33:44:55")
        self.assertEqual((result.returncode, result.stdout), (0, "02:11:22:33:44:55\n"))
        self.assertEqual(calls, ["pdt_data_1", "Factory", "u-boot-env"])

    def test_failed_read_does_not_use_its_output(self):
        result, calls = self.lookup(PDT_MAC="02:00:00:00:00:01", PDT_RC="1",
                                    ENV_MAC="02:11:22:33:44:55")
        self.assertEqual(result.stdout, "02:11:22:33:44:55\n")
        self.assertEqual(len(calls), 3)

    def test_invalid_macs_fail_without_output(self):
        for invalid in ("", "00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff",
                        "01:11:22:33:44:55", "02:11:22:33:44",
                        "02:11:22:33:44:gg", "02:11:22:33:44:55\nextra"):
            with self.subTest(mac=invalid):
                result, _ = self.lookup(PDT_MAC=invalid, FACTORY_MAC=invalid, ENV_MAC=invalid)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.manifest = self.directory / "firmware.manifest"
        self.packages = images.REQUIRED | {"mihomo"}
        self.write_manifest()
        self.upgrade = self.directory / f"test-{images.DEVICE}-squashfs-sysupgrade.itb"
        self.recovery = self.directory / f"test-{images.DEVICE}-initramfs-recovery.itb"
        self.write_fit(self.upgrade)
        self.write_fit(self.recovery)

    def write_manifest(self):
        self.manifest.write_text("".join(f"{p} - 1.0\n" for p in sorted(self.packages)))

    @staticmethod
    def write_fit(path, size=4096):
        with path.open("wb") as stream:
            stream.write(struct.pack(">II", 0xD00DFEED, 40) + bytes(32))
            stream.truncate(size)

    def test_complete_outputs_pass(self):
        images.verify(self.directory)

    def test_capacity_boundary(self):
        images.verify_fit(self.upgrade, 4096)
        self.write_fit(self.upgrade, 4097)
        with self.assertRaisesRegex(ValueError, "allowed 40..4096"):
            images.verify_fit(self.upgrade, 4096)

    def test_flash_budget_is_applied_to_sysupgrade(self):
        self.write_fit(self.upgrade, images.FIT_LIMIT + 1)
        with self.assertRaisesRegex(ValueError, "allowed"):
            images.verify(self.directory)

    def test_missing_manifest_is_fatal(self):
        self.manifest.unlink()
        with self.assertRaisesRegex(ValueError, "manifest"):
            images.verify(self.directory)

    def test_duplicate_manifest_is_fatal(self):
        shutil.copy2(self.manifest, self.directory / "other.manifest")
        with self.assertRaisesRegex(ValueError, "found 2"):
            images.verify(self.directory)

    def test_missing_recovery_is_fatal(self):
        self.recovery.unlink()
        with self.assertRaisesRegex(ValueError, "recovery"):
            images.verify(self.directory)

    def test_other_device_cannot_substitute_for_sysupgrade(self):
        self.upgrade.rename(self.directory / "test-other-device-sysupgrade.itb")
        with self.assertRaisesRegex(ValueError, "sysupgrade"):
            images.verify(self.directory)

    def test_invalid_fit_is_fatal(self):
        self.upgrade.write_bytes(b"not-a-fit" * 10)
        with self.assertRaisesRegex(ValueError, "invalid FIT"):
            images.verify(self.directory)

    def test_missing_or_conflicting_package_is_fatal(self):
        for packages in (self.packages - {"nikki"}, self.packages - {"mihomo"},
                         self.packages | {"kmod-mt7915e"}):
            with self.subTest(packages=packages):
                self.packages = packages
                self.write_manifest()
                with self.assertRaises(ValueError):
                    images.verify(self.directory)

    def test_mihomo_meta_provider_passes(self):
        self.packages = self.packages - {"mihomo"} | {"mihomo-meta"}
        self.write_manifest()
        images.verify(self.directory)


class PatchTests(unittest.TestCase):
    OLD = ('\t\twan_mac=$(mtd_get_mac_ascii pdt_data_1 ethaddr)\n'
           '\t\tlan_mac=$(macaddr_add "$wan_mac" 1)\n'
           '\t\tlabel_mac=$wan_mac\n')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.top = Path(self.tmp.name)
        mediatek = self.top / "target/linux/mediatek"
        (mediatek / "dts").mkdir(parents=True)
        (mediatek / "image").mkdir()
        (mediatek / "image/filogic.mk").write_text("")
        self.base = mediatek / "filogic/base-files"
        self.network = self.base / "etc/board.d/02_network"
        self.network.parent.mkdir(parents=True)
        self.network.write_text(self.OLD)

    def apply(self):
        env = dict(os.environ, TEST_PYTHON=Path(sys.executable).as_posix())
        # Use the Python running these tests, including on Windows/Git Bash.
        command = 'python3() { "$TEST_PYTHON" "$@"; }; export -f python3; bash "$1" "$2"'
        return subprocess.run([BASH, "-c", command, "_",
                               (ROOT / "scripts/apply-nx30pro-112m.sh").as_posix(),
                               self.top.as_posix()], env=env, text=True, capture_output=True, encoding="utf-8")

    def test_patch_is_idempotent(self):
        first = self.apply()
        self.assertEqual(first.returncode, 0, first.stderr)
        patched = self.network.read_bytes()
        second = self.apply()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.network.read_bytes(), patched)
        self.assertTrue((self.base / "lib/functions/nx30pro-mac.sh").is_file())

    def test_changed_upstream_stanza_fails(self):
        self.network.write_text("changed upstream\n")
        result = self.apply()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to skip", result.stderr)

    def test_legacy_fallback_patch_is_replaced(self):
        legacy = ("mtd_get_mac_ascii pdt_data_1 ethaddr 2>/dev/null || "
                  "mtd_get_mac_ascii Factory ethaddr 2>/dev/null || "
                  "fw_printenv -n ethaddr 2>/dev/null")
        self.network.write_text(self.OLD.replace("mtd_get_mac_ascii pdt_data_1 ethaddr", legacy))
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("wan_mac=$(nx30pro_get_mac)", self.network.read_text())
        self.assertNotIn(legacy, self.network.read_text())

    def test_empty_mac_does_not_generate_lan_mac(self):
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stderr)
        code = self.network.read_text().replace(
            ". /lib/functions/nx30pro-mac.sh", 'nx30pro_get_mac() { return 1; }')
        code = 'macaddr_add() { echo "must-not-run"; };\n' + code
        result = subprocess.run([SHELL, "-c", code + 'printf "%s|%s" "$wan_mac" "$lan_mac"'],
                                text=True, capture_output=True, encoding="utf-8")
        self.assertEqual((result.returncode, result.stdout), (0, "|"))


if __name__ == "__main__":
    unittest.main()
