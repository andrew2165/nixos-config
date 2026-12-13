"""Install a signed, self-contained GRUB menu that only chainloads EFI images.

Called by NixOS's external bootloader hook. Keys and firmware enrollment are
managed locally by the owner, never generated or enrolled by this program.

The stock NixOS GRUB installer does not integrate the signed boot chain this
host needs. This hook packages the kernel, initrd and command line into signed
UKIs, embeds the NixOS/Windows menu in signed GRUB, and refreshes retained boot
generations during nixos-install and nixos-rebuild bootloader updates.
"""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


MODULES = "part_gpt fat normal chain search search_fs_uuid search_fs_file reboot halt"


def run(*args):
    result = subprocess.run([str(a) for a in args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed ({result.returncode}):\n{result.stdout}")
    return result.stdout.strip()


def grub_quote(value):
    # Values become GRUB literals, never executable menu text.
    return "'" + str(value).replace("'", "'\\''") + "'"


def generations(current, profiles, limit):
    candidates = sorted(profiles.glob("system-*-link"),
                        key=lambda p: int(p.name.split("-")[1]), reverse=True)
    selected = []
    for path in [current, *candidates]:
        path = path.resolve(strict=True)
        if path in selected:
            continue
        document = json.loads((path / "boot.json").read_text())
        spec = document["org.nixos.bootspec.v1"]
        if spec["system"] != "x86_64-linux":
            raise ValueError(f"Unsupported platform in {path}")
        if spec.get("initrdSecrets") or document.get("org.nixos.specialisation.v1"):
            raise ValueError(f"Unsupported initrd secrets or specialisations in {path}")
        selected.append(path)
        if len(selected) == limit:
            break
    return selected


def menu(entries, esp_uuid):
    if not re.fullmatch(r"[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4}", esp_uuid):
        raise ValueError("Expected the FAT ESP filesystem UUID")
    # No login/password handler is registered: the console and entry editing
    # stay locked. Only the explicit --unrestricted menu entries can run.
    lines = ['set superusers="disabled"', 'export superusers',
             'set default=0', 'set timeout=10']
    for title, filename in entries:
        if not re.fullmatch(r"nixos-[a-f0-9]{32}\.efi", filename):
            raise ValueError("Invalid UKI filename")
        lines += [f"menuentry {grub_quote(title)} --unrestricted {{",
                  f"  search --no-floppy --fs-uuid --set=root {esp_uuid}",
                  f"  chainloader /EFI/nixos-desktop/{filename}", '  boot', '}']
    lines += ["menuentry 'Windows Boot Manager (separate drive)' --unrestricted {",
              '  search --no-floppy --file --set=root /EFI/Microsoft/Boot/bootmgfw.efi',
              '  chainloader /EFI/Microsoft/Boot/bootmgfw.efi', '  boot', '}',
              "menuentry 'Restart' --unrestricted { reboot; }",
              "menuentry 'Power off' --unrestricted { halt; }"]
    return "\n".join(lines) + "\n"


def atomic_copy(source, destination):
    # Same-filesystem rename prevents leaving a partially copied EFI executable.
    temporary = destination.with_suffix(destination.suffix + ".new")
    with source.open("rb") as src, temporary.open("wb") as dst:
        shutil.copyfileobj(src, dst)
        dst.flush()
        os.fsync(dst.fileno())
    os.replace(temporary, destination)


def install(settings, current, profiles, esp_uuid):
    esp = Path(settings["esp"])
    tools = settings["tools"]
    certificate = Path(settings["certificate"])
    key = Path(settings["key"])
    for path in (key, certificate):
        if not path.is_file():
            raise ValueError(f"Missing {path}; create local signing keys first (see README.md)")
    if key.stat().st_mode & 0o077:
        raise ValueError("Secure Boot private key must be accessible only to its owner")

    systems = generations(current, profiles, settings["configurationLimit"])
    directory = esp / "EFI/nixos-desktop"
    directory.mkdir(parents=True, exist_ok=True)
    entries = []
    # Build and verify every artifact before replacing the installed GRUB image.
    with tempfile.TemporaryDirectory(prefix="desktop-secure-boot-") as tmp:
        work = Path(tmp)
        artifacts = []
        for system in systems:
            spec = json.loads((system / "boot.json").read_text())["org.nixos.bootspec.v1"]
            name = "nixos-" + hashlib.sha256(str(system).encode()).hexdigest()[:32] + ".efi"
            cmdline = work / "cmdline"
            params = [f"init={spec['init']}", *spec["kernelParams"]]
            # Preserve each kernel argument as a single token, including spaces.
            if any('"' in p or '\\' in p or '\n' in p or '\x00' in p for p in params):
                raise ValueError("Unsupported quote, backslash, newline or NUL in kernel parameters")
            cmdline.write_text(" ".join(f'"{p}"' if ' ' in p else p for p in params))
            unsigned = work / "unsigned.efi"
            signed = work / name
            run(tools["ukify"], "--config=/dev/null", "build",
                f"--stub={tools['stub']}", f"--linux={spec['kernel']}",
                f"--initrd={spec['initrd']}", f"--cmdline=@{cmdline}",
                f"--os-release=@{system / 'etc/os-release'}", f"--output={unsigned}")
            run(tools["sbsign"], "--key", key, "--cert", certificate,
                "--output", signed, unsigned)
            run(tools["sbverify"], "--cert", certificate, signed)
            artifacts.append((signed, directory / name))
            entries.append((spec["label"], name))

        grub_config = work / "grub.cfg"
        grub_config.write_text(menu(entries, esp_uuid))
        run(tools["grubCheck"], grub_config)
        unsigned_grub = work / "grub.efi"
        # No shim is used. EFI chainloader uses firmware LoadImage to validate
        # the signed UKIs/Windows loader. No linux/initrd/configfile commands or
        # external modules are installed, and no unsigned grub.cfg is loaded.
        run(tools["grub"], "--format=x86_64-efi", "--disable-shim-lock",
            f"--modules={MODULES}", f"--install-modules={MODULES}",
            "--locales=", "--fonts=", f"--output={unsigned_grub}",
            f"boot/grub/grub.cfg={grub_config}")
        signed_grub = work / "grubx64.efi"
        run(tools["sbsign"], "--key", key, "--cert", certificate,
            "--output", signed_grub, unsigned_grub)
        run(tools["sbverify"], "--cert", certificate, signed_grub)

        for source, destination in artifacts:
            atomic_copy(source, destination)
        atomic_copy(signed_grub, directory / "grubx64.efi")
        # Delete only our obsolete UKIs, after publishing the new signed menu.
        retained = {filename for _, filename in entries}
        for old in directory.glob("nixos-*.efi"):
            if re.fullmatch(r"nixos-[a-f0-9]{32}\.efi", old.name) and old.name not in retained:
                old.unlink()
    print(f"Installed signed GRUB and {len(entries)} signed UKIs in {directory}")
    print("Firmware entry must point to \\EFI\\nixos-desktop\\grubx64.efi (see README.md)")


def main():
    settings = json.loads(Path(sys.argv[1]).read_text())
    current = Path(sys.argv[2])
    # Refuse to write boot artifacts into an unmounted /boot on the root disk.
    filesystem, esp_uuid = run(settings["tools"]["findmnt"], "--noheadings",
                               "--output", "FSTYPE,UUID", "--mountpoint", settings["esp"]).split()
    if filesystem != "vfat":
        raise ValueError("The configured ESP must be a mounted FAT filesystem")
    with open("/run/lock/desktop-secure-boot.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        install(settings, current, Path("/nix/var/nix/profiles"), esp_uuid)


if __name__ == "__main__":
    main()
