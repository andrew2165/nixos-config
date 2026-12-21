{ config, pkgs, ... }:

let
  # Enable only after preparing signing keys and firmware trust (see README).
  signedGrub = false;
in
{
  imports = [
    ./hardware-configuration.nix
    ./steam/steam.nix
    ./steam/sunshine.nix
    ./zotero/zotero.nix
    (if signedGrub then ./secure-boot.nix else {
      boot.loader = {
        systemd-boot.enable = false;
        efi.canTouchEfiVariables = true;
        grub = {
          enable = true;
          efiSupport = true;
          device = "nodev";
          configurationLimit = 5;
          # Find Windows on its own ESP without mounting it during rebuilds.
          extraEntries = ''
            menuentry "Windows Boot Manager" {
              insmod part_gpt
              insmod fat
              insmod chain
              search --no-floppy --file --set=root /EFI/Microsoft/Boot/bootmgfw.efi
              chainloader /EFI/Microsoft/Boot/bootmgfw.efi
            }
          '';
        };
      };
    })
  ];

  hardware.enableRedistributableFirmware = true;
  hardware.bluetooth.enable = true;
  networking.hostName = "nixosDesktop";
  console.keyMap = "us";


  networking.networkmanager = {
    enable = true;
    settings = {
      # Enable wake on LAN with network manager
      connection = {
        "ethernet.wake-on-lan" = 64;
      };
    };
  };

  # Set your time zone.
  time.timeZone = "America/Los_Angeles";

  # Select internationalisation properties.
  i18n.defaultLocale = "en_US.UTF-8";

  i18n.extraLocaleSettings = {
    LC_ADDRESS = "en_US.UTF-8";
    LC_IDENTIFICATION = "en_US.UTF-8";
    LC_MEASUREMENT = "en_US.UTF-8";
    LC_MONETARY = "en_US.UTF-8";
    LC_NAME = "en_US.UTF-8";
    LC_NUMERIC = "en_US.UTF-8";
    LC_PAPER = "en_US.UTF-8";
    LC_TELEPHONE = "en_US.UTF-8";
    LC_TIME = "en_US.UTF-8";
  };

  # Enable the X11 windowing system.
  # You can disable this if you're only using the Wayland session.
  services.xserver.enable = true;

  # Enable the KDE Plasma Desktop Environment.
  services.displayManager = {
    sddm.enable = true;
    defaultSession = "plasma";

    # Sunshine needs a graphical session after a cold boot without a local login.
    autoLogin = {
      enable = true;
      user = "andrew";
    };
  };
  services.desktopManager.plasma6.enable = true;

  # Lock the local desktop after Sunshine's automatic login and on resume
  # so an unattended wake does not leave the session open for local use.
  environment.etc."xdg/kscreenlockerrc".text = ''
    [Daemon]
    LockOnStart=true
    LockOnResume=true
  '';

  # Configure keymap in X11
  services.xserver.xkb = {
    layout = "us";
    variant = "";
  };

  # Connect displays to the RTX card. This desktop does not need PRIME offload.
  services.xserver.videoDrivers = [ "nvidia" ];
  hardware.graphics = {
    enable = true;
    # Optional libraries for 32-bit Wine/Steam applications.
    enable32Bit = true;
  };
  hardware.nvidia = {
    # Blackwell (RTX 50 series) requires NVIDIA's open kernel modules.
    # The userspace driver is still unfree.
    open = true;
    package = config.boot.kernelPackages.nvidiaPackages.stable;
    modesetting.enable = true;
    nvidiaSettings = true;

    # Preserve video memory across suspend/resume; no laptop runtime power gating.
    powerManagement.enable = true;
    powerManagement.finegrained = false;
  };

  # Enable CUPS to print documents.
  services.printing.enable = false;

  # Enable sound with pipewire.
  services.pulseaudio.enable = false;
  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    alsa.support32Bit = true;
    pulse.enable = true;
    # If you want to use JACK applications, uncomment this
    # jack.enable = true;
  };

  users.users.andrew = {
    isNormalUser = true;
    description = "Andrew";
    extraGroups = [
      "networkmanager"
      "wheel"
      "kvm"
    ];
    openssh.authorizedKeys.keys = [
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAICZCeaMfoy/5Tef0FnIkLrqhE6BIvjL+XfIDXczkTiDR andrew"
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHFTSJ+CahcqGec/tsOcZDxsAyFQ1h8TxCgVxq1bSePr jonathanstewart"
    ];
    packages = with pkgs; [ 
      kdePackages.kate 
      thunderbird 
      chatgpt
      google-chrome
    ];
  };

  programs.firefox.enable = true;

  nixpkgs.config.allowUnfree = true;

  nix.settings.experimental-features = [ "nix-command" "flakes" ];
  nix.gc.automatic = true;

  environment.systemPackages = with pkgs; [
    vim
    wget
    fastfetch
    git
    manix
    htop
    nixfmt
    tmux
    efibootmgr
    gnome-mines
    (callPackage ./strata/strata.nix { })
    ethtool
    mangohud
  ];

  services.tailscale.enable = true;
  services.openssh = {
    enable = true;
    openFirewall = false;
    settings = {
      PasswordAuthentication = false;
      KbdInteractiveAuthentication = false;
      PermitRootLogin = "no";
    };
  };
  networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 22 ];

  services.flatpak.enable = true;
  systemd.services.flatpak-repo = {
    wantedBy = [ "multi-user.target" ];
    path = [ pkgs.flatpak ];
    script = ''
      flatpak remote-add --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
    '';
  };

  # Keep this at the release used for the desktop's first installation.
  system.stateVersion = "26.11";
}
