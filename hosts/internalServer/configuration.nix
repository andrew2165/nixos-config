{ pkgs, ... }:

{

  # Temporary fix to mitigate copy/fail vuln
  # https://discourse.nixos.org/t/is-nixos-affected-by-copy-fail-edit-yes-it-is/77317/5
  boot.kernelPackages = pkgs.lib.mkIf (pkgs.lib.versionOlder pkgs.linux.version "6.18.22") (
    pkgs.lib.mkDefault pkgs.linuxPackages_6_18
  );

  # Run as a vm, ename QEMU guest agent
  services.qemuGuest.enable = true;

  nix.settings.experimental-features = [ "nix-command" "flakes" ];

  imports = [
    ../../common/nix-trusted-keys.nix
    # Include hardware scan
    ./hardware-configuration.nix
    ./containers.nix
    ./anki-server/anki-server.nix
    ./networking
    ./pocket-id/pocket-id.nix
    ./paperless/paperless.nix
    ./mealie/mealie.nix
    ./planka/planka.nix
  ];

  environment.systemPackages = with pkgs; [
    vim
    git
    fastfetch
    htop
    tmux
    manix # for looking up nix documentation
    nixfmt
    cifs-utils
    #podman-compose
    docker
    docker-compose
    rsync
  ];

  # TODO: Review applicable CVEs for the kernel, system packages and container images.
  # TODO: Recheck nixos-26.11 for OpenSSL 3.5.10 or later, or backported fixes.
  # Update the nixpkgs lock, verify the selected package, and rerun the VM suite.
  # Deploy the default branch daily. Update and review flake.lock in Git.
  system.autoUpgrade = {
    enable = true;
    flake = "github:andrew2165/nixos-config#internalServer";
    dates = "04:00";
    allowReboot = false;
  };

  time.timeZone = "America/Los_Angeles";
  i18n.defaultLocale = "en_US.UTF-8";
  console.keyMap = "us";

  boot.loader.grub.enable = true;
  boot.loader.grub.device = "/dev/sda";
  boot.initrd.availableKernelModules = [
    "ahci"
    "xhci_pci"
    "virtio_pci"
    "virtio_scsi"
    "sd_mod"
    "sr_mod"
    "ext4"
  ];
  boot.loader.grub.configurationLimit = 5; # Number of configs retained

  nix.optimise.automatic = true;
  nix.optimise.dates = [ "03:45" ]; # Optional; allows customizing optimisation schedule

  users.users = {
    root.hashedPassword = "!"; # Disable root login
    andrew = {
      name = "andrew";
      isNormalUser = true;
      extraGroups = [ "wheel" ];
      openssh.authorizedKeys.keys = [
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAICZCeaMfoy/5Tef0FnIkLrqhE6BIvjL+XfIDXczkTiDR andrew"
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHFTSJ+CahcqGec/tsOcZDxsAyFQ1h8TxCgVxq1bSePr jonathanstewart"
      ];
    };
  };

  security = {
    apparmor.enable = true;
    forcePageTableIsolation = true;
    protectKernelImage = true;
    sudo = {
      execWheelOnly = true;
      wheelNeedsPassword = true;
    };
  };

  nixpkgs.config.allowUnfree = true;
  nix.settings.allowed-users = [ "@wheel" ];

  services.openssh = {
    enable = true;
    openFirewall = false;
    settings = {
      AllowUsers = [ "andrew" ];
      LoginGraceTime = 30;
      MaxAuthTries = 3;
      PermitRootLogin = "no";
      PermitEmptyPasswords = false;
      PermitUserEnvironment = false;
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
    };
  };

  networking.hostName = "internalServer"; # Define your hostname.

  boot.kernel.sysctl = {
    "kernel.kptr_restrict" = 2;
    "kernel.dmesg_restrict" = 1;
    "kernel.unprivileged_bpf_disabled" = 1;
    "net.core.bpf_jit_harden" = 2;
    "kernel.yama.ptrace_scope" = 1;
    "fs.protected_fifos" = 2;
    "fs.protected_regular" = 2;
    "fs.protected_hardlinks" = 1;
    "fs.protected_symlinks" = 1;
  };

  system.stateVersion = "24.11";
}
