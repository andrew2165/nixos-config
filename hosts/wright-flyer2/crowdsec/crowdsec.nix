{ config, lib, pkgs, ... }:

let
  caddy = config.services.caddy;
  engine = config.services.crowdsec;
  data = engine.settings.config.config_paths.data_dir;
  keyFile = "/var/lib/caddy-bouncer/key.env";
in
{
  services.crowdsec = {
    enable = true;
    hub = {
      collections = [
        "crowdsecurity/caddy"
        "crowdsecurity/whitelist-good-actors"
        "crowdsecurity/appsec-virtual-patching"
        "crowdsecurity/appsec-generic-rules"
      ];
      # Keep the shared Linux parsers without importing the SSH collection.
      parsers = [ "crowdsecurity/syslog-logs" "crowdsecurity/geoip-enrich" "crowdsecurity/dateparse-enrich" ];
    };
    readOnlyPaths = [ caddy.logDir ];
    settings = {
      simulation.simulation = false;
      config = {
        api.server.listen_uri = "127.0.0.1:8080";
        # The native setup service registers once and persists credentials locally.
        api.server.online_client.credentials_path = "${data}/online_api_credentials.yaml";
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
        {
          source = "appsec";
          listen_addr = "127.0.0.1:7422";
          appsec_configs = [ "crowdsecurity/appsec-default" ]
            ++ map (item: item.name) engine.settings.appsecConfigs;
          labels.type = "appsec";
        }
      ];
    };
  };

  # Only root can write Caddy's environment. Run cscli as the database owner.
  systemd.services.crowdsec-caddy-key = {
    after = [ "crowdsec-setup.service" ];
    wants = [ "crowdsec-setup.service" ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      StateDirectory = "caddy-bouncer";
      StateDirectoryMode = "0700";
      UMask = "0077";
    };
    script = ''
      if [ ! -s "${keyFile}" ]; then
        key=$(${pkgs.util-linux}/bin/setpriv --reuid=${engine.user} --regid=${engine.group} --clear-groups \
          ${engine.package}/bin/cscli bouncers add wright-flyer2-caddy -o raw)
        [[ "$key" =~ ^[A-Za-z0-9+/]{43}$ ]]
        printf 'CROWDSEC_API_KEY=%s\n' "$key" > "${keyFile}.tmp"
        mv "${keyFile}.tmp" "${keyFile}"
      fi
    '';
  };
  services.caddy.environmentFile = keyFile;
  systemd.services.caddy = {
    requires = [ "crowdsec-caddy-key.service" ];
    after = [ "crowdsec-caddy-key.service" ];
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
