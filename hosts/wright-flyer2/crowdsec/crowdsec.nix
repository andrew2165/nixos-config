{ config, lib, ... }:

let
  caddy = config.services.caddy;
in
{
  services.crowdsec = {
    enable = true;
    hub.collections = [ "crowdsecurity/linux" "crowdsecurity/caddy" ];
    readOnlyPaths = [ caddy.logDir ];
    settings = {
      # Detect locally without issuing remediation decisions or enrolling online.
      simulation.simulation = true;
      config = {
        api.server.listen_uri = "127.0.0.1:8080";
        prometheus.enabled = false;
      };
      acquisitions = [
        {
          source = "file";
          filenames = map (name: "${caddy.logDir}/${name}.log") [
            "jellyfin"
            "test"
            "test-one"
            "pocket-id"
            "mealie"
          ];
          labels.type = "caddy";
        }
      ];
    };
  };

  # Only the running engine needs access to group-readable logs. The upstream
  # module grants journal access by default, but we only consume access logs.
  users.users.crowdsec.extraGroups = lib.mkForce [ ];
  systemd.services.crowdsec = {
    after = [ "caddy.service" ];
    serviceConfig = {
      SupplementaryGroups = [ caddy.group ];
      InaccessiblePaths = [ "-${caddy.dataDir}" "-/run/agenix" ];
    };
  };
}
