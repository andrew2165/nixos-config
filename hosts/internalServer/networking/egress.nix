{ config, pkgs, ... }:
let
  nft = "${pkgs.nftables}/bin/nft";
  rules = pkgs.replaceVars ./egress.nft {
    tailscalePort = toString config.services.tailscale.port;
  };
  load = "${nft} -f ${rules}";
in
{
  # Install before networking starts. Keep the existing NixOS input firewall
  # and Docker's own tables intact. A reload replaces this table atomically.
  systemd.services.internalServer-egress = {
    description = "Restrict internalServer and Docker access to private networks";
    wantedBy = [ "sysinit.target" ];
    wants = [ "network-pre.target" ];
    before = [ "network-pre.target" "shutdown.target" ];
    after = [ "systemd-modules-load.service" ];
    conflicts = [ "shutdown.target" ];
    unitConfig.DefaultDependencies = false;
    reloadIfChanged = true;
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      ExecStart = load;
      ExecReload = load;
      ExecStop = "${nft} destroy table inet internalserver_egress";
    };
  };

  # Do not start containers if the policy could not be installed.
  systemd.services.docker = {
    requires = [ "internalServer-egress.service" ];
    after = [ "internalServer-egress.service" ];
  };
}
