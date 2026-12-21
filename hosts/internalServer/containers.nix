{ pkgs, ... }:

let
  tailscaleIPv4 = "100.122.79.75";
in
{
  virtualisation.containers.enable = true;
  virtualisation.docker = {
    enable = true;
    autoPrune = {
      enable = true;
      dates = "weekly";
    };
    daemon.settings = {
      "live-restore" = true;
      "no-new-privileges" = true;
      "userland-proxy" = false;
    };
  };

  # Compose services publish only on this address. Waiting for it here gives
  # every stack one consistent dependency instead of duplicating retry loops.
  systemd.services.internalServer-tailscale-ready = {
    description = "Wait for the internalServer Tailscale address";
    path = [
      pkgs.coreutils
      pkgs.gnugrep
      pkgs.tailscale
    ];
    script = ''
      set -eu

      for attempt in $(seq 1 60); do
        if tailscale ip -4 2>/dev/null | grep -Fxq "${tailscaleIPv4}"; then
          exit 0
        fi
        sleep 2
      done

      echo "Timed out waiting for Tailscale address ${tailscaleIPv4}" >&2
      exit 1
    '';
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
    };
    requires = [ "tailscaled.service" ];
    after = [ "tailscaled.service" ];
  };
}
