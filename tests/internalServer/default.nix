# On nixosDesktop run: nix run -L .#internalServer-integration
{ ... }:
let
  # All three VMs share two isolated networks. The LAN addresses never
  # leave QEMU, and the simulated tailnet needs no real Tailscale login.
  network = tailnet: lan: {
    networking.useDHCP = false;
    virtualisation.interfaces = {
      tailscale0.vlan = 1;
      lan0.vlan = 2;
    };
    networking.interfaces = {
      tailscale0.ipv4.addresses = [
        { address = tailnet; prefixLength = 10; }
      ];
      lan0.ipv4.addresses = [
        { address = lan; prefixLength = 24; }
      ];
    };
  };

  share = path: {
    inherit path;
    "read only" = "no";
    "valid users" = "fixture";
  };
in
{
  name = "internal-server-integration";
  # The production module sets nixpkgs.config.allowUnfree.
  node.pkgsReadOnly = false;
  defaults.nixpkgs.hostPlatform = "x86_64-linux";

  nodes.server = { pkgs, ... }: {
    imports = [
      (network "100.122.79.75" "192.168.50.1")
      ./server.nix
    ];
    # TEST-NET-3 stands in for a public destination on the isolated VLAN.
    networking.interfaces.lan0.ipv4.addresses = [
      { address = "203.0.113.1"; prefixLength = 24; }
    ];
    environment.systemPackages = [ pkgs.dig pkgs.util-linux ];
  };

  nodes.tanker = { pkgs, ... }: {
    imports = [ (network "100.113.228.33" "192.168.50.3") ];
    virtualisation.restrictNetwork = true;
    networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 445 ];
    # The independent client confirms the LAN listener is really open.
    networking.firewall.interfaces.lan0.allowedTCPPorts = [ 445 ];
    users.users.fixture = {
      isSystemUser = true;
      group = "users";
    };
    environment.systemPackages = [ pkgs.samba ];
    systemd.tmpfiles.rules = map (dir: "d /srv/${dir} 0770 fixture users -") [
      "backups"
      "paperless"
      "paperless/data"
      "paperless/media"
      "paperless/backup"
      "paperless/ingest"
    ];
    services.samba = {
      enable = true;
      nmbd.enable = false;
      settings = {
        global.security = "user";
        self-hosted-services = share "/srv/backups";
        paperless = share "/srv/paperless";
      };
    };
  };

  nodes.client = { pkgs, ... }: {
    imports = [ (network "100.122.79.76" "192.168.50.2") ];
    # One HTTP listener on both addresses distinguishes a blocked private
    # destination from a broken route or a general Docker forwarding failure.
    networking.interfaces.lan0.ipv4.addresses = [
      { address = "203.0.113.2"; prefixLength = 24; }
    ];
    networking.firewall.interfaces.lan0 = {
      allowedTCPPorts = [ 53 8080 ];
      allowedUDPPorts = [ 53 ];
    };
    services.dnsmasq = {
      enable = true;
      resolveLocalQueries = false;
      settings = {
        no-resolv = true;
        address = [ "/public.test/203.0.113.2" ];
      };
    };
    systemd.services.lan-probe = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        DynamicUser = true;
        PrivateTmp = true;
        ExecStart = "${pkgs.python3}/bin/python -m http.server 8080 --bind 0.0.0.0 --directory /tmp";
      };
      after = [ "network-addresses-lan0.service" ];
    };
    # WebAuthn needs a domain. Resolve it only inside the test client.
    networking.hosts."100.122.79.75" = [ "pocket-id.test" ];
    virtualisation.restrictNetwork = true;
    environment.systemPackages = [
      (pkgs.python3.withPackages (ps: [ ps.requests ps.pillow ]))
    ];
    environment.etc."checks.py".source = ./checks.py;
    environment.etc."test-font.ttf".source = "${pkgs.dejavu_fonts}/share/fonts/truetype/DejaVuSans.ttf";
  };

  testScript = builtins.readFile ./driver.py;
}
