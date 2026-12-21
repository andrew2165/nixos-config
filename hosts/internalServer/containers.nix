{ ... }:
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
}
