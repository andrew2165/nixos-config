# On x86_64 Linux run: nix run -L .#wright-flyer2-integration
{ caddyPkgs, hostCaddy }:
{ ... }:
let
  # Preserve the result of the actual poweroff transaction across server boots.
  recordStop = pkgs: pkgs.writeShellScript "record-kuma-stop" ''
    read -r boot < /proc/sys/kernel/random/boot_id
    printf '%s\n' "$SERVICE_RESULT" >> "/var/lib/$1.$boot.stop-results"
  '';

  network = tail: wan: {
    networking.useDHCP = false;
    virtualisation.interfaces = {
      tailscale0.vlan = 1;
      wan0.vlan = 2;
    };
    networking.interfaces = {
      tailscale0.ipv4.addresses = [ { address = tail; prefixLength = 10; } ];
      wan0.ipv4.addresses = [ { address = wan; prefixLength = 24; } ];
    };
    networking.hosts."100.64.0.2" = [ "issuer.test" "meals.test" ];
    networking.hosts."100.64.0.3" = [ "media.test" ];
  };
in {
  name = "wright-flyer2-integration";
  node.pkgsReadOnly = false;
  defaults.nixpkgs.hostPlatform = "x86_64-linux";

  nodes.server = { config, lib, pkgs, ... }: {
    imports = [
      ../../hosts/wright-flyer2/configuration.nix
      (network "100.86.9.58" "192.0.2.1")
    ];
    options.age.secrets = lib.mkOption { type = lib.types.lazyAttrsOf lib.types.attrs; };
    config = {
      _module.args.caddyPkgs = caddyPkgs;
      assertions = [ {
        assertion = config.services.caddy.package.outPath == hostCaddy.outPath;
        message = "The integration VM must run the same Caddy build as wright-flyer2.";
      } {
        assertion = config.services.crowdsec.settings.config.api.server.online_client.credentials_path == null;
        message = "The integration VM must never register with CrowdSec Central API.";
      } ];
      age.secrets.wright-flyer-caddyfile.path = ./Caddyfile;
      boot.loader.grub.enable = lib.mkForce false;
      swapDevices = lib.mkForce [ ];
      users.users.andrew.openssh.authorizedKeys.keys = lib.mkForce [ ];
      users.users.root.hashedPassword = lib.mkForce null;
      services.tailscale.enable = lib.mkForce false;
      virtualisation = { cores = 2; memorySize = 2048; diskSize = 8192; };
      environment.systemPackages = [ hostCaddy pkgs.sqlite pkgs.curl pkgs.jq ];
      environment.etc."expected-caddy-version".text = "v${hostCaddy.version}";
      networking.interfaces.eth0.ipv4.addresses = [
        { address = "10.0.2.15"; prefixLength = 24; }
      ];
      networking.defaultGateway = { address = "10.0.2.2"; interface = "eth0"; };
      networking.nameservers = [ "10.0.2.3" ];

      virtualisation.oci-containers.containers.uptime-kuma-uptime-kuma = {
        environment.UPTIME_KUMA_DB_TYPE = "sqlite";
        # Only the client VM can answer monitor.lab.test after uplink isolation.
        extraOptions = [ "--dns=100.64.0.2" ];
      };
      # Do not register disposable machines or send test signals to the Central API.
      services.crowdsec.settings.config.api.server.online_client.credentials_path = lib.mkForce null;
      services.crowdsec.settings.simulation.exclusions = [ "crowdsecurity/http-generic-test" ];
      # The standard Hub test is out-of-band. Add a separate, harmless in-band
      # marker in this VM so the driver can prove a denial before proxying.
      services.crowdsec.settings.appsecConfigs = [ {
        name = "local/wf2-check";
        default_remediation = "ban";
        inband_rules = [ "local/wf2-marker" ];
      } ];
      systemd.tmpfiles.rules = [ "d /etc/crowdsec/appsec-rules 0750 crowdsec crowdsec -" ];
      environment.etc."crowdsec/appsec-rules/wf2-marker.yaml".text = ''
        name: local/wf2-marker
        description: Isolated integration test marker
        rules:
          - zones: [URI]
            match:
              type: equals
              value: /wf2-waf-marker
        labels:
          service: http
          type: test
          confidence: 0
          spoofable: 3
          behavior: http:test
          label: VM test marker
      '';
      # The driver uses per-file counters and the benign Hub trigger only in the VM.
      services.crowdsec.hub.scenarios = [ "crowdsecurity/http-generic-test" ];
      services.crowdsec.settings.config.prometheus = lib.mkForce {
        enabled = true;
        listen_addr = "127.0.0.1";
        listen_port = 6060;
      };
      # Finish the native module's Hub downloads before isolating the VM.
      systemd.services.crowdsec-setup.serviceConfig = {
        RemainAfterExit = true;
        TimeoutStartSec = "15min";
      };
      # Take the provisioning uplink down before Caddy can resolve any names.
      systemd.services.caddy = {
        requires = [ "cache-kuma.service" ];
        after = [ "cache-kuma.service" "network-addresses-tailscale0.service" ];
      };
      systemd.services.cache-kuma = {
        requires = [ "crowdsec-setup.service" ];
        after = [ "network-online.target" "crowdsec-setup.service" ];
        wants = [ "network-online.target" ];
        path = [ pkgs.podman pkgs.iproute2 ];
        serviceConfig = { Type = "oneshot"; RemainAfterExit = true; TimeoutStartSec = "10min"; };
        script = ''
          image=${lib.escapeShellArg config.virtualisation.oci-containers.containers.uptime-kuma-uptime-kuma.image}
          podman image exists "$image" || podman pull "$image"
          ip link set eth0 down
        '';
      };
      systemd.services.podman-uptime-kuma-uptime-kuma = {
        requires = [ "cache-kuma.service" ];
        after = [ "cache-kuma.service" "network-addresses-tailscale0.service" ];
        serviceConfig.ExecStopPost = lib.mkAfter [ "${recordStop pkgs} %n" ];
      };
      systemd.services."podman-network-uptime-kuma_default".serviceConfig.ExecStopPost =
        lib.mkAfter [ "${recordStop pkgs} %n" ];
      # A live listener makes the negative test sensitive to blanket trust.
      systemd.services.canary = {
        wantedBy = [ "multi-user.target" ];
        serviceConfig.ExecStart = "${pkgs.python3}/bin/python -m http.server 9099 --bind 0.0.0.0 --directory /var/empty";
      };
    };
  };

  nodes.client = { pkgs, ... }: {
    imports = [ (network "100.64.0.2" "192.0.2.2") ];
    virtualisation.restrictNetwork = true;
    # The test scenario suppresses repeated alerts from one source for five minutes.
    networking.interfaces.wan0.ipv4.addresses = [
      { address = "192.0.2.3"; prefixLength = 24; }
      { address = "192.0.2.4"; prefixLength = 24; }
      { address = "192.0.2.5"; prefixLength = 24; }
    ];
    networking.interfaces.tailscale0.ipv4.addresses = [
      { address = "100.64.0.3"; prefixLength = 10; }
    ];
    networking.hosts."192.0.2.1" = [
      "id.lab.test" "mealie.lab.test" "test.lab.test" "test-two.lab.test" "jellyfin.lab.test"
    ];
    networking.firewall.interfaces.tailscale0 = {
      allowedTCPPorts = [ 53 1411 9925 8096 ];
      allowedUDPPorts = [ 53 ];
    };
    services.dnsmasq = {
      enable = true;
      resolveLocalQueries = false;
      settings = {
        no-resolv = true;
        address = [ "/monitor.lab.test/100.64.0.2" ];
      };
    };
    environment.systemPackages = [ pkgs.curl (pkgs.python3.withPackages (p: [ p.requests p.python-socketio ])) ];
    environment.etc."checks.py".source = ./checks.py;
    systemd.services.fixtures = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig.ExecStart = "${pkgs.python3.withPackages (p: [ p.pyjwt p.cryptography ])}/bin/python ${./fixtures.py}";
    };
  };
  testScript = builtins.readFile ./driver.py;
}
