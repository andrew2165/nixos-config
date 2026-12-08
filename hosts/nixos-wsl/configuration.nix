{ pkgs, ... }:

{
  networking.hostName = "nixos-wsl";
  wsl.enable = true;

  nix.settings = {
    experimental-features = [ "nix-command" "flakes" ];
    # Keep the signing key on the WSL host with root-only access.
    secret-key-files = [ "/etc/nix/keys/nixos-wsl-1.sec" ];
  };

  environment.systemPackages = [ pkgs.git ];
  system.stateVersion = "25.05";
}
