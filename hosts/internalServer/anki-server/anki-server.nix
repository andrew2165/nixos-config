{ pkgs, ... }:
let
  image = import ./image.nix { inherit pkgs; };
  password = ../../../secrets/anki-sync-password.age;
  compose = "docker compose --project-name anki-server -f ${./docker-compose.yaml}";
in
{
  users.groups.anki-secret.gid = 38080;
  age.secrets.anki-sync-password = {
    file = password;
    group = "anki-secret";
    mode = "0440";
  };

  systemd.services.anki-server-docker-compose = {
    description = "Anki sync server on Tailscale";
    wantedBy = [ "multi-user.target" ];
    requires = [ "docker.service" "internalServer-tailscale-ready.service" ];
    after = [ "docker.service" "internalServer-tailscale-ready.service" ];
    path = [ pkgs.docker pkgs.docker-compose ];
    restartTriggers = [ password ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      TimeoutStartSec = "6min";
    };
    script = ''
      set -eu
      test -s /run/agenix/anki-sync-password
      docker volume inspect anki-server_anki-sync-server-data >/dev/null
      docker load --input ${image}
      ${compose} up --detach --wait --wait-timeout 180
    '';
    preStop = ''
      ${compose} down
    '';
  };
}
