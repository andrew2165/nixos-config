{ config, caddyPkgs, ... }: {

    age.secrets.wright-flyer-caddyfile = {
        file = ./../../../secrets/wright-flyer-caddyfile.age;
        owner = "caddy";
    };


    # Keep install checks disabled for plugin subdirectory false positives.
    # See https://github.com/NixOS/nixpkgs/issues/430090
    services.caddy = {
        #user = "caddy";
        enable = true;
        configFile = config.age.secrets.wright-flyer-caddyfile.path;
        package = caddyPkgs.caddy.withPlugins {
            plugins = [ 
                "github.com/greenpau/caddy-security@v1.8.1"
                "github.com/hslatman/caddy-crowdsec-bouncer/http@v0.15.0"
            ];
            # Update this hash when the Caddy or plugin sources change.
            hash = "sha256-m3Z3b6AqUd2pamR74OklMDGhgbJRBQ9sExNtG+9BH0g=";
            doInstallCheck = false;
        };
        logDir = "/var/log/caddy";
    };

 
}
