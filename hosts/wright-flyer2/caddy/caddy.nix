{ config, caddyPkgs, ... }: {

    age.secrets.wright-flyer-caddyfile = {
        file = ./../../../secrets/wright-flyer-caddyfile.age;
        owner = "caddy";
    };


    # File writer changes require a restart, even when the Caddyfile is unchanged.
    environment.etc."caddy/access-log.caddy".source = ./access-log.caddy;
    environment.etc."caddy/crowdsec.caddy".source = ./crowdsec.caddy;
    systemd.services.caddy.restartTriggers = [ ./access-log.caddy ./crowdsec.caddy ];

    # Keep install checks disabled for plugin subdirectory false positives.
    # See https://github.com/NixOS/nixpkgs/issues/430090
    services.caddy = {
        #user = "caddy";
        enable = true;
        configFile = config.age.secrets.wright-flyer-caddyfile.path;
        package = caddyPkgs.caddy.withPlugins {
            plugins = [ 
                "github.com/greenpau/caddy-security@v1.8.1"
                "github.com/hslatman/caddy-crowdsec-bouncer/http@v0.15.2"
            ];
            # Update this hash when the Caddy or plugin sources change.
            hash = "sha256-Dk7A7GqVnJYxLRpFspltf0jyBGZJrTRAe498DHIzC70=";
            doInstallCheck = false;
        };
        logDir = "/var/log/caddy";
    };

 
}
