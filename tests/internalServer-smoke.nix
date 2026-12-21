{ ... }:
let
  # Keep the whole tailnet range on the private test VLAN.
  peer = address: {
    virtualisation.interfaces.tailscale0.vlan = 1;
    networking.useDHCP = false;
    networking.interfaces.tailscale0.ipv4.addresses = [
      { inherit address; prefixLength = 10; }
    ];
  };
in
{
  name = "internal-server-smoke";

  nodes.server = { lib, pkgs, ... }: {
    imports = [
      ../hosts/internalServer/containers.nix
      ../hosts/internalServer/networking/tailscale-ready.nix
      (peer "100.122.79.75")
    ];
    virtualisation.memorySize = 3072;
    virtualisation.diskSize = 8192;
    security.apparmor.enable = true;
    networking.firewall.interfaces.tailscale0.allowedTCPPorts = [ 1411 ];

    # Use QEMU user networking for image pulls, without joining a real tailnet.
    networking.interfaces.eth0.ipv4.addresses = [
      { address = "10.0.2.15"; prefixLength = 24; }
    ];
    networking.defaultGateway = { address = "10.0.2.2"; interface = "eth0"; };
    networking.nameservers = [ "10.0.2.3" ];
    systemd.services.internalServer-tailscale-ready = {
      requires = lib.mkForce [ ];
      after = lib.mkForce [ "network.target" ];
      script = lib.mkForce ''
        ${pkgs.iproute2}/bin/ip -4 addr show tailscale0 | grep -Fq '100.122.79.75/'
      '';
    };
  };

  nodes.client = { pkgs, ... }: {
    imports = [ (peer "100.122.79.76") ];
    virtualisation.restrictNetwork = true;
    environment.systemPackages = [ pkgs.redis ];
  };

  testScript = ''
    from datetime import timedelta

    start_all()
    with subtest("Boot Docker and check the simulated Tailscale interface"):
        server.wait_for_unit("docker.service")
        client.wait_for_unit("multi-user.target")
        server.succeed("systemctl start internalServer-tailscale-ready.service")
        server.succeed("grep -q Y /sys/module/apparmor/parameters/enabled")

    with subtest("Pull images from Docker Hub and GHCR over QEMU user networking"):
        print(server.succeed("ip route", "cat /etc/resolv.conf"))
        for registry in ("registry-1.docker.io", "ghcr.io"):
            server.wait_until_succeeds(f"getent ahostsv4 {registry}", timeout=timedelta(minutes=1))
        for image in ("docker.io/library/redis:8", "ghcr.io/pocket-id/pocket-id:v3.3.0"):
            server.succeed(f"docker pull {image}", timeout=timedelta(minutes=5))

    with subtest("Serve a disposable Redis probe on the simulated application port"):
        server.succeed("ip link set eth0 down")
        server.succeed(
            "docker run --pull=never -d --name probe -p 100.122.79.75:1411:6379 "
            "redis:8 redis-server --requirepass test-only"
        )
        server.succeed("docker inspect -f '{{.AppArmorProfile}}' probe | grep -x docker-default")
        client.wait_until_succeeds(
            "REDISCLI_AUTH=test-only redis-cli -h 100.122.79.75 -p 1411 ping | grep -x PONG",
            timeout=timedelta(minutes=1),
        )
  '';
}
