import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("verify_images", ROOT / "scripts/verify-images.py")
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name)
        platform = self.source / "target/linux/mediatek"
        (platform / "dts").mkdir(parents=True)
        (platform / "image").mkdir()
        partitions = []
        for label, (offset, size) in validator.LAYOUT.items():
            readonly = "read-only;" if label in validator.READ_ONLY else ""
            partitions.append(f'partition@{offset:x} {{ label = "{label}"; '
                              f'reg = <0x{offset:x} 0x{size:x}>; {readonly} }};')
        dts = ('model = "H3C Magic NX30 Pro";\n'
               'compatible = "h3c,magic-nx30-pro", "mediatek,mt7981";\n'
               'compatible = "linux,ubi"; volname = "fit";\n' + "\n".join(partitions))
        (platform / "dts/mt7981b-h3c-magic-nx30-pro.dts").write_text(dts)
        self.mk = platform / "image/filogic.mk"
        self.nx30 = ("define Device/h3c_magic-nx30-pro\n"
                     "  DEVICE_DTS := mt7981b-h3c-magic-nx30-pro\n"
                     "  IMAGE_SIZE := 65536k\nendef\n")
        # Another device must not satisfy a broken NX30 Pro definition.
        self.other = self.nx30.replace("define Device/h3c_magic-nx30-pro", "define Device/other")
        self.mk.write_text(self.nx30 + self.other)
        packages = validator.REQUIRED | validator.TEMPLATE_DEPS
        cfg = ("CONFIG_TARGET_MULTI_PROFILE=y\n"
               "CONFIG_TARGET_DEVICE_mediatek_filogic_DEVICE_h3c_magic-nx30-pro=y\n"
               "CONFIG_TARGET_ROOTFS_PARTSIZE=160\n" +
               "".join(f"CONFIG_PACKAGE_{pkg}=y\n" for pkg in sorted(packages)))
        (self.source / ".config").write_text(cfg)

    def test_upstream_64m_layout_and_default_partsize_pass(self):
        validator.source_check(self.source)

    def test_other_device_cannot_hide_wrong_image_size(self):
        self.mk.write_text(self.nx30.replace("65536k", "114688k") + self.other)
        with self.assertRaisesRegex(ValueError, "NX30 Pro IMAGE_SIZE"):
            validator.source_check(self.source)

    def test_other_device_cannot_hide_wrong_dts(self):
        self.mk.write_text(self.nx30.replace("DEVICE_DTS := mt7981b-h3c-magic-nx30-pro",
                                            "DEVICE_DTS := different-device") + self.other)
        with self.assertRaisesRegex(ValueError, "wrong upstream device DTS"):
            validator.source_check(self.source)

    def test_similar_dts_name_is_rejected(self):
        self.mk.write_text(self.nx30.replace("DEVICE_DTS := mt7981b-h3c-magic-nx30-pro",
                                            "DEVICE_DTS := mt7981b-h3c-magic-nx30-pro-mtkuboot"))
        with self.assertRaisesRegex(ValueError, "wrong upstream device DTS"):
            validator.source_check(self.source)


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / "bin"
        self.config = self.root / "verified-config"
        self.output = self.root / "artifacts"
        self.source.mkdir()
        self.config.mkdir()
        self.packages = validator.REQUIRED | validator.TEMPLATE_DEPS
        self.write_manifest()
        for filename in ("profiles.json", "config.buildinfo", "feeds.buildinfo", "version.buildinfo"):
            (self.source / filename).write_text("build metadata\n")
        (self.config / "source.commit").write_text("974dbf44040bc1cfab57611729da0f231f8e68ae\n")
        for ending in ("initramfs-recovery.itb", "squashfs-sysupgrade.itb"):
            (self.source / f"test-{validator.PROFILE}-{ending}").write_bytes(b"image payload")

    def write_manifest(self):
        (self.source / "test.manifest").write_text(
            "".join(f"{pkg} - 1.0\n" for pkg in sorted(self.packages)))

    def collect(self):
        # Isolate artifact assembly from FIT parsing; the real build artifact
        # is separately run through the unmocked CLI during validation.
        with patch.object(validator, "verify", side_effect=lambda path, recovery: f"{path.name}: OK"):
            validator.images(self.source, self.output, self.config)

    def test_checksums_cover_report_and_every_output(self):
        self.collect()
        rows = [line.split("  ", 1) for line in (self.output / "sha256sums").read_text().splitlines()]
        indexed = {name: digest for digest, name in rows}
        files = {p.name for p in self.output.iterdir()} - {"sha256sums"}
        self.assertEqual(set(indexed), files)
        self.assertIn("image-report.txt", indexed)
        for name, digest in indexed.items():
            self.assertEqual(digest, hashlib.sha256((self.output / name).read_bytes()).hexdigest())

    def test_upstream_feed_and_version_records_are_collected(self):
        self.collect()
        self.assertTrue((self.output / "feeds.buildinfo").is_file())
        self.assertTrue((self.output / "version.buildinfo").is_file())

    def test_missing_template_dependency_is_fatal(self):
        self.packages -= {"hnat-detect"}
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "hnat-detect"):
            self.collect()


if __name__ == "__main__":
    unittest.main()
