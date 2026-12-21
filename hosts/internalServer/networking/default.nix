{ config, ... }:
{
  imports = [
    ./egress.nix
    ./tailscale-ready.nix
    # ./caddy.nix  # Public reverse proxy runs on wright-flyer2.
  ];

  services.tailscale.enable = true;

  networking.firewall = {
    # The public Caddy host reaches Pocket ID and Mealie over Tailscale.
    # internalServer itself does not accept public TCP connections.
    allowedTCPPorts = [ ];
    allowedUDPPorts = [ config.services.tailscale.port ];
    interfaces.tailscale0.allowedTCPPorts = [
      22
      1337
      1411
      8080 # Anki sync
      8092
      9925
    ];

    # NetBIOS connection tracking for the Paperless SMB mount.
    extraCommands = "iptables -t raw -A OUTPUT -p udp -m udp --dport 137 -j CT --helper netbios-ns";
  };

  boot.kernel.sysctl = {
    "net.ipv4.conf.all.accept_redirects" = 0;
    "net.ipv4.conf.default.accept_redirects" = 0;
    "net.ipv6.conf.all.accept_redirects" = 0;
    "net.ipv6.conf.default.accept_redirects" = 0;
  };
}
