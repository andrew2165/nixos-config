{ ... }:

{
  services.sunshine = {
    enable = true;
    autoStart = true;
    capSysAdmin = true; # Allow KMS screen capture on Wayland.
    openFirewall = false;
    # Use the connector name so display enumeration order can change across boots.
    settings.output_name = "DP-1";
  };

  # Allow Moonlight over Tailscale. Keep the admin UI (TCP 47990) behind SSH.
  networking.firewall.interfaces.tailscale0 = {
    allowedTCPPorts = [ 47984 47989 48010 ];
    allowedUDPPorts = [ 47998 47999 48000 48002 48010 ];
  };
}
