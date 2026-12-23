"""Exercise the actual host firewall, Caddy package and Podman unit."""

import json
import time
from datetime import timedelta
from shlex import quote


def tcp(address: str, port: int) -> str:
    return f"timeout 4 bash -c 'exec 3<>/dev/tcp/{address}/{port}'"


KUMA = "uptime-kuma-uptime-kuma"
NETWORK_UNIT = "podman-network-uptime-kuma_default.service"
KUMA_UNIT = f"podman-{KUMA}.service"
CADDY_LOGS = ("jellyfin", "test", "test-one", "pocket-id", "mealie")


def check_shutdown(boot_id: str) -> None:
    failures = []
    for unit in (KUMA_UNIT, NETWORK_UNIT):
        status, output = server.execute(f"cat /var/lib/{unit}.{boot_id}.stop-results")
        if status or output.splitlines() != ["success"]:
            failures.append(f"{unit}: {output.strip() or 'missing stop result'}")
    assert not failures, "Unclean shutdown: " + ", ".join(failures)


def check_redaction() -> None:
    config = json.loads(server.succeed(
        "caddy adapt --adapter caddyfile --config /etc/caddy/caddy_config 2>/tmp/adapt.err "
        "|| { cat /tmp/adapt.err >&2; exit 1; }"
    ))
    writers = [log.get("writer", {}) for log in config["logging"]["logs"].values()]
    for name in CADDY_LOGS:
        path = f"/var/log/caddy/{name}.log"
        writer = next(w for w in writers if w.get("filename") == path)
        assert writer["mode"] == "0640", path
        assert writer["roll_size_mb"] == 10 and writer["roll_keep"] == 5, path
        assert writer["roll_keep_days"] == 14, path

    trace = client.succeed("python /etc/checks.py log-request").strip()
    assert len(trace) == 32 and trace.isalnum()
    # A unique positive marker prevents empty or previous-boot logs passing.
    for name in CADDY_LOGS:
        server.wait_until_succeeds(
            f"grep -Fq 'trace={trace}' /var/log/caddy/{name}.log",
            timeout=timedelta(seconds=10),
        )
    server.succeed(
        "grep -Fq '/caddy-security/oauth2/test-two/authorization-code-callback' /var/log/caddy/test.log",
        "grep -Fq '/caddy-security/oauth2/mealie/authorization-code-callback' /var/log/caddy/mealie.log",
        "journalctl --sync",
        "journalctl -b -u caddy.service --no-pager -o cat > /tmp/caddy-journal",
        "grep -Fq 'Successful login' /tmp/caddy-journal",
        # Fail on matching credentials or unreadable files. Never print the lines.
        "rc=0; grep -E 'wf2-secret-|fixture-(generic_test|mealie|test-two)|eyJ[A-Za-z0-9_-]+\\.eyJ' "
        "/tmp/caddy-journal /var/log/caddy/*.log >/dev/null || rc=$?; test $rc -eq 1",
    )


def check_crowdsec() -> None:
    server.succeed(
        "cscli lapi status",
        "test \"$(stat -c '%U:%a' /var/lib/caddy-bouncer/key.env)\" = root:600",
        "test ! -e /var/lib/crowdsec/data/online_api_credentials.yaml",
    )
    for port in (8080, 6060, 7422):
        listeners = server.succeed(f"ss -H -lnt 'sport = :{port}' | awk '{{print $4}}'")
        assert listeners.strip() == f"127.0.0.1:{port}", listeners
    # Successful parses prove the engine can read and understand each real log.
    for name in CADDY_LOGS:
        server.wait_until_succeeds(
            "curl -fsS http://127.0.0.1:6060/metrics | "
            "grep '^cs_parser_hits_ok_total{' | "
            f"grep -F 'source=\"/var/log/caddy/{name}.log\"' | "
            "awk '$NF > 0 { found=1 } END { exit !found }'",
            timeout=timedelta(seconds=30),
        )


def check_detection(source: str, previous_id: int) -> int:
    # The public side of this isolated VLAN uses TEST-NET addresses, outside
    # CrowdSec's private-address exclusions. Never send this to a real domain.
    base = "https://jellyfin.lab.test"
    request = (
        f"curl --interface {source} --resolve jellyfin.lab.test:443:192.0.2.1 "
        f"--cacert /tmp/caddy-root.crt --max-time 10 -fsS -o /dev/null {base}"
    )
    alerts = "cscli alerts list -o json --scenario crowdsecurity/http-generic-test"
    client.succeed(request + "/probe")
    before = json.loads(server.succeed(alerts)) or []
    assert {a["id"] for a in before} == ({previous_id} if previous_id else set()), before

    # The official test scenario raises an alert without requiring an attack or a ban.
    client.succeed(request + "/crowdsec-test-NtktlJHV4TfBSK3wvlhiOBnl")
    match = (
        f'.[] | select(.source.value == "{source}" and .id != {previous_id} '
        'and .scenario == "crowdsecurity/http-generic-test")'
    )
    server.wait_until_succeeds(
        f"{alerts} | jq -e {quote(match)} >/dev/null", timeout=timedelta(seconds=60)
    )
    alert = json.loads(server.succeed(f"{alerts} | jq -e {quote(match)}"))
    assert alert["simulated"] and not alert.get("decisions"), alert
    client.succeed(request + "/probe")
    return int(alert["id"])


def status(source: str, code: int, host: str = "jellyfin", path: str = "/probe") -> str:
    return (
        f"test \"$(curl --interface {source} --resolve {host}.lab.test:443:192.0.2.1 "
        "--cacert /tmp/caddy-root.crt --max-time 8 -sS -o /dev/null -w '%{http_code}' "
        f"https://{host}.lab.test{path})\" = {code}"
    )


def check_bouncer() -> None:
    # Use a dedicated address. A normal request must pass before the ban.
    ip = "192.0.2.4"
    client.succeed(status(ip, 200))
    server.succeed(f"cscli decisions add --ip {ip} --duration 5m --reason vm-check")
    try:
        client.wait_until_succeeds(status(ip, 403), timeout=timedelta(seconds=45))
        for host in ("id", "test", "test-two", "mealie"):
            client.succeed(status(ip, 403, host))
        client.succeed(status("192.0.2.2", 200))
    finally:
        server.succeed(f"cscli decisions delete --ip {ip}")
    client.wait_until_succeeds(status(ip, 200), timeout=timedelta(seconds=45))


def benchmark(label: str) -> None:
    # Read service cgroups directly. The engine stays loaded in both samples.
    counters = (
        "for unit in caddy crowdsec; do "
        "dir=/sys/fs/cgroup/system.slice/$unit.service; "
        "awk '/^usage_usec / {print $2}' $dir/cpu.stat; cat $dir/memory.current; done"
    )
    before = list(map(int, server.succeed(counters).split()))
    result = client.succeed("python /etc/checks.py benchmark").strip()
    after = list(map(int, server.succeed(counters).split()))
    print(f"WF2 benchmark {label}: {result}")
    for i, unit in ((0, "caddy"), (2, "crowdsec")):
        print(f"WF2 {label} {unit}: CPU={(after[i]-before[i])/1000:.1f}ms "
              f"memory={after[i+1]/1048576:.1f}MiB")


def check_appsec() -> None:
    # Compare the same proxy route with only its appsec handler toggled.
    # The IP bouncer stays active. Restore the full config even on failure.
    original = "/etc/caddy/caddy_config"
    reload_cmd = "caddy reload --adapter caddyfile --config "
    server.succeed(
        "sed '/^jellyfin[.]lab[.]test {$/,/^}$/ { /^[[:space:]]*appsec$/d; }' "
        f"{original} > /tmp/baseline.caddy",
        reload_cmd + "/tmp/baseline.caddy",
    )
    marker = "/wf2-waf-marker"
    try:
        client.succeed(status("192.0.2.5", 200, path=marker))
        benchmark("bouncer-only")
    finally:
        server.succeed(reload_cmd + original)
    benchmark("bouncer+appsec")
    client.succeed(status("192.0.2.5", 200), status("192.0.2.5", 403, path=marker))
    client.succeed(status("192.0.2.2", 200))


def check_crash_recovery() -> None:
    # Keep the host's actual Restart=always and RestartSec=60s settings. A
    # deliberate systemctl stop would suppress automatic recovery.
    client.succeed("python /etc/checks.py login")
    caddy_id = server.succeed("systemctl show -p InvocationID --value caddy.service").strip()
    restarts = int(server.succeed("systemctl show -p NRestarts --value crowdsec.service"))
    started = time.monotonic()
    server.succeed("systemctl kill --kill-whom=main --signal=SIGKILL crowdsec.service")
    server.wait_until_succeeds(
        'test "$(systemctl show -p MainPID --value crowdsec.service)" = 0 && '
        'test -z "$(ss -H -lnt \'sport = :7422\')"',
        timeout=timedelta(seconds=15),
    )
    server.succeed("systemctl is-active --quiet caddy.service")
    client.succeed("python /etc/checks.py outage")
    server.wait_until_succeeds(
        f'test "$(systemctl show -p NRestarts --value crowdsec.service)" -gt {restarts} && '
        "systemctl is-active --quiet crowdsec.service && cscli lapi status && "
        "test -n \"$(ss -H -lnt 'sport = :7422')\"",
        timeout=timedelta(minutes=3),
    )
    print(f"WF2 CrowdSec automatic recovery: {time.monotonic() - started:.1f}s")
    assert caddy_id and server.succeed("systemctl show -p InvocationID --value caddy.service").strip() == caddy_id
    client.succeed("python /etc/checks.py recovered")
    # Check a fresh OAuth flow and new decisions without reloading Caddy.
    client.succeed("python /etc/checks.py proxy")
    check_bouncer()


def check_restore() -> None:
    # Use SQLite's online backup API so committed WAL entries are included.
    image = server.succeed("podman inspect --format '{{.Image}}' " + KUMA).strip()
    server.succeed(
        "src=$(podman volume inspect --format '{{.Mountpoint}}' uptime_uptime-kuma-data) && "
        'test -s "$src/kuma.db" && sqlite3 -readonly "$src/kuma.db" ".timeout 10000" '
        '".backup /tmp/kuma-backup.db"',
        # A WAL-mode snapshot may need to create its own shared-memory file.
        "test -s /tmp/kuma-backup.db && "
        "test \"$(sqlite3 /tmp/kuma-backup.db 'PRAGMA integrity_check;')\" = ok",
        "podman volume create kuma-restore",
        "dst=$(podman volume inspect --format '{{.Mountpoint}}' kuma-restore) && "
        'test -n "$dst" && test ! -e "$dst/kuma.db" && '
        'sqlite3 "$dst/kuma.db" ".restore /tmp/kuma-backup.db"',
    )
    # Free the existing tailnet endpoint. Never overwrite the original volume.
    server.succeed(f"systemctl stop {KUMA_UNIT}")
    try:
        server.succeed(
            "podman run -d --name restored-kuma --pull=never --network uptime-kuma_default "
            "--dns=100.64.0.2 -e UPTIME_KUMA_DB_TYPE=sqlite -v kuma-restore:/app/data "
            f"-p 100.86.9.58:8001:3001 {quote(image)}"
        )
        client.wait_until_succeeds("python /etc/checks.py kuma", timeout=timedelta(minutes=2))
        client.succeed("python /etc/checks.py verify")
    finally:
        server.succeed("podman rm -f --ignore restored-kuma", f"systemctl start {KUMA_UNIT}")


def check_container_permissions() -> None:
    info = "podman inspect --format "
    assert server.succeed(info + "'{{.HostConfig.Privileged}}' " + KUMA).strip() == "false"
    image = server.succeed(info + "'{{.Image}}' " + KUMA).strip()
    # Compare with the same local image under Podman's default capability set.
    mask = "grep ^CapBnd: /proc/self/status"
    baseline = server.succeed(
        f"podman run --rm --pull=never --network=none --entrypoint grep {quote(image)} "
        "^CapBnd: /proc/self/status"
    )
    actual = server.succeed(f"podman exec {KUMA} {mask}")
    print(f"Default capabilities: {baseline}Kuma capabilities: {actual}")
    assert int(actual.split()[-1], 16) & ~int(baseline.split()[-1], 16) == 0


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
        "http.handlers.crowdsec v0.15.2",
        "http.handlers.appsec v0.15.2",
    ):
        assert expected in modules, f"Missing or mismatched Caddy module: {expected}"

    # Transfer only the public root certificate over the test driver channel.
    cert = server.succeed(
        "find /var/lib/caddy -path '*/pki/authorities/local/root.crt' -exec base64 -w0 {} +"
    ).strip()
    assert cert, "Caddy did not create its local CA"
    client.succeed(f"echo {quote(cert)} | base64 -d > /tmp/caddy-root.crt")


client.start()
client.wait_for_unit("dnsmasq.service")
client.wait_for_unit("fixtures.service")
client.wait_for_open_port(1411)
first_boot = ""
alert_id = 0
for phase in ("first boot", "reboot"):
    if phase == "reboot":
        server.shutdown()
    server.start()
    server.wait_for_unit("crowdsec-setup.service", timeout=timedelta(minutes=16))
    server.wait_for_unit("cache-kuma.service", timeout=timedelta(minutes=11))
    server.wait_for_unit("sshd.service")
    server.wait_for_unit("caddy.service")
    server.wait_for_unit("crowdsec.service", timeout=timedelta(minutes=2))
    server.wait_for_open_port(7422)
    server.wait_for_open_port(9099)
    boot_id = server.succeed("cat /proc/sys/kernel/random/boot_id").strip()
    if phase == "first boot":
        first_boot = boot_id
    else:
        assert boot_id != first_boot

    with subtest(f"{phase}: public HTTPS and protected OIDC routes"):
        check_caddy()
        client.wait_until_succeeds("python /etc/checks.py proxy", timeout=timedelta(seconds=60))

    with subtest(f"{phase}: Caddy rotation settings and credential redaction"):
        check_redaction()

    with subtest(f"{phase}: native CrowdSec parses all five logs with loopback-only listeners"):
        check_crowdsec()

    with subtest(f"{phase}: CrowdSec detects a test request without blocking the client"):
        source_ip = "192.0.2.2" if phase == "first boot" else "192.0.2.3"
        alert_id = check_detection(source_ip, alert_id)

    with subtest(f"{phase}: Caddy enforces and removes a client-specific CrowdSec ban"):
        check_bouncer()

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

    with subtest(f"{phase}: Kuma permissions and fresh hostname-based HTTP heartbeat"):
        dns = server.succeed("podman network inspect --format '{{.DNSEnabled}}' uptime-kuma_default")
        assert dns.strip() == "false", dns
        check_container_permissions()
        mode = "create" if phase == "first boot" else "verify"
        client.succeed(f"python /etc/checks.py {mode}")

with subtest("CrowdSec crash, fail-closed requests, session recovery and large uploads"):
    check_crash_recovery()

with subtest("AppSec in-band marker denial and request latency comparison"):
    check_appsec()

with subtest("Restore a live Kuma backup into a clean volume and verify a new heartbeat"):
    check_restore()

with subtest("A valid login without the Mealie role must be forbidden"):
    server.succeed(
        "sed 's|action add role mealie/user|action add role other/user|' "
        "/etc/caddy/caddy_config > /tmp/denied.caddy",
        "caddy reload --adapter caddyfile --config /tmp/denied.caddy",
    )
    client.wait_until_succeeds("python /etc/checks.py forbidden", timeout=timedelta(seconds=45))

with subtest("An offline Jellyfin upstream fails visibly"):
    client.succeed("systemctl stop fixtures.service", "python /etc/checks.py offline")

# Check last so teardown regressions do not mask the other reboot tests.
with subtest("Kuma and its Podman network stopped cleanly during poweroff"):
    check_shutdown(first_boot)
