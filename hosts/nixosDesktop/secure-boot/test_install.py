"""Linux integration test: build/sign the real GRUB and UKIs on a fake ESP.

Usage: python3 test_install.py SETTINGS_JSON TOPLEVEL
No firmware variables or block devices are accessed. Keys are disposable.
"""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

spec = importlib.util.spec_from_file_location("secure_grub", Path(__file__).with_name("install.py"))
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


def main():
    settings = json.loads(Path(sys.argv[1]).read_text())
    system = Path(sys.argv[2])
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        esp = work / "esp"
        profiles = work / "profiles"
        profiles.mkdir()
        (profiles / "system-1-link").symlink_to(system)
        settings.update(esp=str(esp), key=str(work / "db.key"), certificate=str(work / "db.pem"))
        installer.run("openssl", "req", "-new", "-x509", "-newkey", "rsa:2048",
                      "-nodes", "-days", "1", "-subj", "/CN=DISPOSABLE BUILD TEST/",
                      "-keyout", settings["key"], "-out", settings["certificate"])
        Path(settings["key"]).chmod(0o600)
        assert installer.generations(system, profiles, 5) == [system.resolve()]
        # Exercise quoting through GRUB's parser, including a malicious-looking title.
        cfg = work / "test.cfg"
        cfg.write_text(installer.menu([("title ' ; reboot; #", "nixos-" + "a" * 32 + ".efi")], "ABCD-1234"))
        installer.run(settings["tools"]["grubCheck"], cfg)
        for bad_uuid in ("", "ABCD-1234; reboot", "$(reboot)"):
            try:
                installer.menu([], bad_uuid)
            except ValueError:
                pass
            else:
                raise AssertionError("Untrusted UUID accepted")

        installer.install(settings, system, profiles, "ABCD-1234")
        artifacts = sorted((esp / "EFI/nixos-desktop").glob("*.efi"))
        assert len(artifacts) == 2, artifacts
        assert not (esp / "EFI/Microsoft").exists()
        for artifact in artifacts:
            installer.run(settings["tools"]["sbverify"], "--cert", settings["certificate"], artifact)
            # Alter signed code/data, not just an unsigned PE checksum field.
            damaged = work / "tampered.efi"
            data = bytearray(artifact.read_bytes())
            data[0x1000] ^= 1
            damaged.write_bytes(data)
            result = subprocess.run([settings["tools"]["sbverify"], "--cert",
                                     settings["certificate"], str(damaged)], capture_output=True)
            assert result.returncode != 0, f"Tampered signature accepted: {artifact}"
        # A missing signing key must leave the previous bootloader untouched.
        before = (esp / "EFI/nixos-desktop/grubx64.efi").read_bytes()
        Path(settings["key"]).unlink()
        try:
            installer.install(settings, system, profiles, "ABCD-1234")
        except ValueError:
            pass
        else:
            raise AssertionError("Missing key was accepted")
        assert (esp / "EFI/nixos-desktop/grubx64.efi").read_bytes() == before
        print("PASS: signed GRUB/UKI generation, signature checks, tamper rejection, quoting, and missing-key preservation")


if __name__ == "__main__":
    main()
