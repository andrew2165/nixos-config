{ config, lib, pkgs, ... }:

let
  # The locked ukify interpreter is missing pefile at runtime. Keep the fix
  # local to this command rather than changing the system's Python environment.
  ukify = pkgs.writeShellScript "desktop-ukify" ''
    export PYTHONPATH=${pkgs.python3Packages.pefile}/${pkgs.python3.sitePackages}
    exec ${pkgs.systemdUkify}/bin/ukify "$@"
  '';
  settings = pkgs.writeText "desktop-secure-boot.json" (builtins.toJSON {
    esp = config.boot.loader.efi.efiSysMountPoint;
    key = "/var/lib/sbctl/keys/db/db.key";
    certificate = "/var/lib/sbctl/keys/db/db.pem";
    configurationLimit = 5;
    tools = {
      ukify = toString ukify;
      stub = "${config.systemd.package}/lib/systemd/boot/efi/linuxx64.efi.stub";
      grub = "${pkgs.grub2_efi}/bin/grub-mkstandalone";
      grubCheck = "${pkgs.grub2_efi}/bin/grub-script-check";
      sbsign = "${pkgs.sbsigntool}/bin/sbsign";
      sbverify = "${pkgs.sbsigntool}/bin/sbverify";
      findmnt = "${pkgs.util-linux}/bin/findmnt";
    };
  });
  installer = pkgs.writeShellScript "install-desktop-secure-grub" ''
    exec ${pkgs.python3}/bin/python3 ${./secure-boot/install.py} ${settings} "$@"
  '';
in
{
  # This still uses GRUB. The stock installer is replaced because it emits
  # unsigned, mutable grub.cfg/kernel/initrd files instead of signed UKIs.
  boot.loader.grub.enable = false;
  boot.loader.systemd-boot.enable = false;
  boot.loader.external = {
    enable = true;
    installHook = installer;
  };
  system.build.desktopSecureBootSettings = settings;
  boot.loader.efi.efiSysMountPoint = lib.mkDefault "/boot";

  assertions = [
    {
      assertion = config.nixpkgs.hostPlatform.system == "x86_64-linux";
      message = "The desktop signed GRUB installer supports x86_64 UEFI only.";
    }
    {
      assertion = config.boot.initrd.secrets == {} && config.specialisation == {};
      message = "The desktop signed GRUB installer does not yet support initrd secrets or specialisations.";
    }
  ];

  environment.systemPackages = with pkgs; [ sbctl sbsigntool efibootmgr openssl ];
}
