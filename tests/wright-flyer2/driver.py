"""Exercise the actual host firewall, Caddy package and Podman unit."""

from datetime import timedelta
from shlex import quote


def tcp(address: str, port: int) -> str:
    return f"timeout 4 bash -c 'exec 3<>/dev/tcp/{address}/{port}'"


KUMA = "uptime-kuma-uptime-kuma"
PING = "ping -n -c 1 -W 2 100.64.0.2"


def check_ping_permissions() -> None:
    server.succeed("ip route get 100.64.0.2 | grep -w tailscale0", PING)
    info = "podman inspect --format "
    assert server.succeed(info + "'{{.HostConfig.Privileged}}' " + KUMA).strip() == "false"
    image = server.succeed(info + "'{{.Image}}' " + KUMA).strip()
    pid = int(server.succeed(info + "'{{.State.Pid}}' " + KUMA))
    path = server.succeed(f"podman exec {KUMA} sh -c 'readlink -f \"$(command -v ping)\"'").strip()
    assert path.startswith("/")
    print(server.succeed(f"getcap -v /proc/{pid}/root{quote(path)}"))
    print(server.succeed(f"podman exec {KUMA} cat /proc/sys/net/ipv4/ping_group_range"))
    # Compare with the same local image under Podman's default capability set.
    mask = "grep ^CapBnd: /proc/self/status"
    baseline = server.succeed(
        f"podman run --rm --pull=never --network=none --entrypoint grep {quote(image)} "
        "^CapBnd: /proc/self/status"
    )
    actual = server.succeed(f"podman exec {KUMA} {mask}")
    print(f"Default capabilities: {baseline}Kuma capabilities: {actual}")
    assert int(actual.split()[-1], 16) & ~int(baseline.split()[-1], 16) == 0
    server.succeed(f"podman exec {KUMA} {PING}")


def check_caddy() -> None:
    # Check the running process, not just a caddy executable on PATH.
    executable = "/proc/$(systemctl show -p MainPID --value caddy.service)/exe"
    server.succeed(
        f"test {executable} -ef $(command -v caddy)",
        f"test $({executable} version | cut -d' ' -f1) = $(cat /etc/expected-caddy-version)",
        "ip link show eth0 | grep -q 'state DOWN'",
    )
    modules = server.succeed(f"{executable} list-modules --versions").splitlines()
    # Review upgrades explicitly, even if Caddy starts with a different plugin.
    for expected in (
        "security v1.8.1",
        "http.handlers.authenticator v1.8.1",
        "http.handlers.authorization v1.8.1",
        "http.handlers.crowdsec v0.15.0",
    ):
        assert expected in modules, f"Missing or mismatched Caddy module: {expected}"

    # Transfer only the public root certificate over the test driver channel.
    cert = server.succeed(
        "find /var/lib/caddy -path '*/pki/authorities/local/root.crt' -exec base64 -w0 {} +"
    ).strip()
    assert cert, "Caddy did not create its local CA"
    client.succeed(f"echo {quote(cert)} | base64 -d > /tmp/caddy-root.crt")


client.start()
client.wait_for_unit("fixtures.service")
client.wait_for_open_port(1411)
for phase in ("first boot", "reboot"):
    if phase == "reboot":
        server.shutdown()
    server.start()
    server.wait_for_unit("cache-kuma.service", timeout=timedelta(minutes=11))
    server.wait_for_unit("sshd.service")
    server.wait_for_unit("caddy.service")
    server.wait_for_open_port(9099)

    with subtest(f"{phase}: public HTTPS and protected OIDC routes"):
        check_caddy()
        client.wait_until_succeeds("python /etc/checks.py proxy", timeout=timedelta(seconds=60))

    with subtest(f"{phase}: SSH restricted to the simulated tailnet"):
        server.succeed(tcp("100.86.9.58", 9099))
        client.succeed(tcp("192.0.2.1", 80), tcp("100.86.9.58", 22))
        client.fail(tcp("192.0.2.1", 22), tcp("100.86.9.58", 9099))

    with subtest(f"{phase}: Kuma UI, Socket.IO, port binding and volume"):
        server.wait_for_unit("podman-uptime-kuma-uptime-kuma.service")
        client.wait_until_succeeds("python /etc/checks.py kuma", timeout=timedelta(seconds=120))
        client.fail(tcp("192.0.2.1", 8001))
        published = server.succeed("podman port uptime-kuma-uptime-kuma 3001/tcp")
        assert published.strip() == "100.86.9.58:8001", published

    with subtest(f"{phase}: Kuma ping permissions and fresh HTTP and ICMP heartbeats"):
        check_ping_permissions()
        mode = "create" if phase == "first boot" else "verify"
        client.succeed(f"python /etc/checks.py {mode}")

    if phase == "first boot":
        with subtest("Kuma sees ICMP go DOWN and recover while HTTP stays UP"):
            setting = "net.ipv4.icmp_echo_ignore_all"
            client.succeed(f"sysctl -w {setting}=1")
            try:
                server.fail(PING, f"podman exec {KUMA} {PING}")
                client.succeed("python /etc/checks.py blocked")
            finally:
                client.succeed(f"sysctl -w {setting}=0")
            server.succeed(PING, f"podman exec {KUMA} {PING}")
            client.succeed("python /etc/checks.py restored")

with subtest("A valid login without the Mealie role must be forbidden"):
    server.succeed(
        "sed 's|action add role mealie/user|action add role other/user|' "
        "/etc/caddy/caddy_config > /tmp/denied.caddy",
        "caddy reload --adapter caddyfile --config /tmp/denied.caddy",
    )
    client.wait_until_succeeds("python /etc/checks.py forbidden", timeout=timedelta(seconds=45))

with subtest("An offline Jellyfin upstream fails visibly"):
    client.succeed("systemctl stop fixtures.service", "python /etc/checks.py offline")
