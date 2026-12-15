{ pkgs, nixpkgs-unstable, ... }:

let
  zoteroPkgs = import nixpkgs-unstable {
    system = pkgs.stdenv.hostPlatform.system;
    config = {
      # Zotero embeds this end-of-life Firefox ESR build.
      permittedInsecurePackages = [ "firefox-esr-140-bin-unwrapped-140.17.0esr" ];
      allowUnfreePredicate = pkg: (pkg.pname or "") == "firefox-esr-140-bin-unwrapped";
    };
  };
in
{
  users.users.andrew.packages = [ zoteroPkgs.zotero ];
}
