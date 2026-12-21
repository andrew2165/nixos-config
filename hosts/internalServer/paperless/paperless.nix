{ config, pkgs, ... }: {

  networking.firewall.extraCommands = "iptables -t raw -A OUTPUT -p udp -m udp --dport 137 -j CT --helper netbios-ns";
  # https://discourse.nixos.org/t/systemd-mounts-and-systemd-automounts-options-causing-an-error/13796/2

  age.secrets.tanker-paperless-smb-pswd.file = ./../../../secrets/tanker-karakeep-smb-pswd.age;

  # Match the Paperless image's default UID and GID before Docker binds
  # the directory. Only the scheduler's last-run state lives here.
  systemd.tmpfiles.rules = [
    "d /var/lib/paperless-beat 0700 1000 1000 -"
  ];

  systemd.mounts = [
    {
      description = "Paperless mount";
      # Reverse ordering at shutdown keeps the network up through unmount.
      after = [ "internalServer-tailscale-ready.service" ];
      what = "//100.113.228.33/paperless";
      where = "/mnt/paperless";
      type = "cifs";
      options =
        let
          credentials = config.age.secrets.tanker-paperless-smb-pswd.path;
        in
        "credentials=${credentials},rw,file_mode=0777,dir_mode=0777";
    }
  ];
  systemd.automounts = [
    {
      description = "Automount for Paperless NGX";
      where = "/mnt/paperless";
      wantedBy = [ "multi-user.target" ];
      before = [ "paperless-scheduler.service" ];
    }
  ];

  age.secrets.paperless = {
    file = ./../../../secrets/paperless.age;
    # Keep POSTGRES_PASSWORD at the existing initialized value until a
    # deliberate database password rotation is performed.
    owner = "root";
    group = "root";
    mode = "400";
    path = "/etc/paperless/docker-compose.env";
  };

  systemd.services.paperless-docker-compose = {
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
      ./../../../secrets/paperless.age
    ];
    script = ''
      docker compose --project-name paperless -f ${./docker-compose.yml} \
          up --detach --wait --wait-timeout 180
    '';
    preStop = ''
      docker compose --project-name paperless -f ${./docker-compose.yml} down
    '';
    wantedBy = [ "multi-user.target" ];
    wants = [ "mnt-paperless.automount" ];
    requires = [
      "docker.service"
      "internalServer-tailscale-ready.service"
    ];
    after = [
      "docker.service"
      "docker.socket"
      "internalServer-tailscale-ready.service"
      "mnt-paperless.automount"
      # Stop the containers before systemd unmounts their CIFS bind sources.
      "mnt-paperless.mount"
    ];
  };

}
