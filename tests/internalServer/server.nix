{ lib, pkgs, ... }:
let
  # Anki is loaded from the Nix store, so only pull registry images here.
  stacks = [ "mealie" "paperless" "planka" "pocket-id" ];
  composeFile = name: ../../hosts/internalServer + "/${name}/docker-compose.yml";
in
{
  imports = [
    ../../hosts/internalServer/configuration.nix
    ./fixtures.nix
  ];

  # Use the test driver's disks and console, never the production boot disk.
  disabledModules = [ ../../hosts/internalServer/hardware-configuration.nix ];
  boot.loader.grub.enable = lib.mkForce false;
  services.qemuGuest.enable = lib.mkForce false;
  # Keep both boots on the local revision even if the test crosses 04:00.
  system.autoUpgrade.enable = lib.mkForce false;
  users.users.root.hashedPasswordFile = lib.mkForce null;
  users.users.andrew.openssh.authorizedKeys.keys = lib.mkForce [ ];
  virtualisation = {
    cores = 4;
    memorySize = 10240;
    diskSize = 32768;
  };

  # QEMU user networking is only needed to populate the Docker image cache.
  # No Tailscale login, exit node, or physical network bridge is involved.
  services.tailscale.enable = lib.mkForce false;
  networking.interfaces.eth0.ipv4.addresses = [
    { address = "10.0.2.15"; prefixLength = 24; }
  ];
  networking.defaultGateway = { address = "10.0.2.2"; interface = "eth0"; };
  networking.nameservers = [ "10.0.2.3" ];

  # Avoid scheduled activity and the encrypted API backup script. The driver
  # invokes the real database backup explicitly after writing a recipe.
  systemd.timers.mealie-backup.enable = false;
  systemd.timers.mealie-db-backup.enable = false;
  systemd.services = lib.recursiveUpdate {
    mealie-trigger-backup.enable = false;
    mealie-rsync.enable = false;

    # Reproduce the external volume used by the existing sync server.
    anki-server-docker-compose.preStart = ''
      # Seed once. A missing volume after reboot must fail the test.
      if test -e /var/lib/anki-seeded; then
        exit 0
      fi
      docker volume create anki-server_anki-sync-server-data >/dev/null
      docker run --rm --pull=never --network none \
        -v anki-server_anki-sync-server-data:/anki_data redis:8 \
        sh -ec 'mkdir -p /anki_data/admin
                touch /anki_data/admin/previous-install
                chown 1000:1000 /anki_data /anki_data/admin'
      touch /var/lib/anki-seeded
    '';

    # All production units already wait for this gate. Pull images
    # before their normal startup timeouts begin, then cut off the uplink.
    internalServer-tailscale-ready = {
      requires = lib.mkForce [ "docker.service" ];
      wants = [ "network-online.target" ];
      # The simulated address unit plays the role of tailscaled at shutdown.
      after = lib.mkForce [
        "docker.service"
        "network-online.target"
        "network-addresses-tailscale0.service"
      ];
      path = [ pkgs.iproute2 pkgs.docker pkgs.docker-compose ];
      serviceConfig.TimeoutStartSec = "20min";
      script = lib.mkForce ''
        set -euo pipefail
        ip -4 addr show tailscale0 | grep -Fq '100.122.79.75/'
        if [ ! -e /var/lib/images-ready ]; then
          ${lib.concatMapStringsSep "\n" (name: ''
            docker compose --project-name ${name} -f ${composeFile name} pull
          '') stacks}
          touch /var/lib/images-ready
        fi
        ip route flush dev eth0
        ip link set eth0 down
      '';
    };
  } (lib.genAttrs (map (name: "${name}-docker-compose") (stacks ++ [ "anki-server" ])) (_: {
    # Keep the first Compose failure visible to wait_for_unit.
    serviceConfig.Restart = lib.mkForce "no";
    # Production restart triggers refer to encrypted files.
    restartTriggers = lib.mkForce [ ];
  }));
}
