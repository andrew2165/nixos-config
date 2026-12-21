{ config, pkgs, ... }: {

  age.secrets.pocket-id-env = {
    file = ./../../../secrets/pocket-id-env.age;
    path = "/etc/pocket-id/.env";
  };

  systemd.services.pocket-id-docker-compose = {
    path = [
      pkgs.docker-compose
      pkgs.docker
    ];
    serviceConfig = {
      Type = "oneshot";
      RemainAfterExit = true;
      Restart = "on-failure";
      RestartSec = "15s";
      TimeoutStartSec = "6min";
    };
    restartTriggers = [
      ./../../../secrets/pocket-id-env.age
    ];
    script = ''
      docker compose --project-name pocket-id -f ${./docker-compose.yml} \
          up --detach --wait --wait-timeout 180
    '';
    preStop = ''
      docker compose --project-name pocket-id -f ${./docker-compose.yml} down
    '';
    wantedBy = [ "multi-user.target" ];
    requires = [
      "docker.service"
      "internalServer-tailscale-ready.service"
    ];
    after = [
      "docker.service"
      "docker.socket"
      "internalServer-tailscale-ready.service"
    ];
  };

}
