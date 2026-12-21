"""NixOS test driver. The HTTP client and its saved IDs survive the server reboot."""

import json
from datetime import timedelta

stacks = ("pocket-id", "mealie", "paperless", "planka")
units = " ".join(f"-u {name}-docker-compose.service" for name in stacks)


def check_containers() -> None:
    # Inspect only security and networking metadata. Full inspect output
    # includes environment variables, which don't belong in failure logs.
    config = server.succeed(
        "docker inspect -f '{{.Name}} {{.AppArmorProfile}} {{json .HostConfig.PortBindings}}' $(docker ps -q)"
    )
    assert len(config.splitlines()) == 8, config
    published = []
    for line in config.splitlines():
        name, profile, bindings = line.split(" ", 2)
        assert profile == "docker-default", name
        for addresses in (json.loads(bindings) or {}).values():
            for address in addresses:
                assert address["HostIp"] == "100.122.79.75", name
                published.append(int(address["HostPort"]))
    assert sorted(published) == [1337, 1411, 8092, 9925], published


def check_server() -> None:
    # Image downloads can take much longer than Compose's health checks.
    server.wait_for_unit("docker.service")
    server.wait_for_unit(
        "internalServer-tailscale-ready.service", timeout=timedelta(minutes=21)
    )
    server.fail("ip route show default | grep -q '^default'")
    for name in stacks:
        server.wait_for_unit(
            f"{name}-docker-compose.service", timeout=timedelta(minutes=7)
        )

    server.succeed(
        "grep -q Y /sys/module/apparmor/parameters/enabled",
        "systemctl is-active firewall",
        "systemctl is-active sshd",
        "ls /mnt/paperless/media/ /mnt/mealie/",
        "findmnt -t cifs -M /mnt/paperless -S //100.113.228.33/paperless",
        "findmnt -t cifs -M /mnt/mealie -S //100.113.228.33/self-hosted-services",
    )
    server.fail("systemctl is-active caddy")
    check_containers()
    client.succeed("python /etc/checks.py network")


with subtest("Provide authenticated, empty Tanker shares before the first mount"):
    tanker.start()
    tanker.wait_for_unit("samba-smbd.service")
    tanker.succeed("printf 'test-only\\ntest-only\\n' | smbpasswd -s -a fixture")
    client.start()
    client.wait_for_unit("multi-user.target")

scheduler_errors = []
previous_containers = set()
try:
    for phase in ("create", "verify"):
        if phase == "verify":
            with subtest("Power cycle only internalServer and reuse its local disk"):
                server.shutdown()
        server.start()
        with subtest(
            f"{phase}: production services, CIFS, AppArmor and network exposure"
        ):
            check_server()
            # Compose runs "down" on shutdown. Reusing an old container can
            # hide a failed stop even if Docker starts it successfully again.
            current = set(server.succeed("docker ps -q").split())
            reused = previous_containers & current
            assert not reused, f"Containers survived Compose teardown: {reused}"
            previous_containers = current

        for name in stacks:
            with subtest(f"{phase}: {name} from a separate client"):
                client.succeed(
                    f"python /etc/checks.py {phase} {name}",
                    timeout=timedelta(minutes=6),
                )

        # A healthy HTTP endpoint can hide a crashing Celery Beat worker.
        # Check before Compose removes this boot's containers on shutdown.
        with subtest(f"{phase}: collect Paperless scheduler diagnostics"):
            logs = server.succeed("docker logs paperless-webserver-1 2>&1")
            schedule = "/var/lib/paperless-beat/celerybeat-schedule.db"
            if f". db -> {schedule}" not in logs:
                scheduler_errors.append(f"{phase}: scheduler did not use local storage")
            # Check the host side of the bind mount as well as the CLI output.
            if server.execute(f"test -s {schedule}")[0] != 0:
                scheduler_errors.append(f"{phase}: missing local schedule database")
            if (
                "beat raised exception" in logs
                or "Removing corrupted schedule file" in logs
            ):
                scheduler_errors.append(f"{phase}: Paperless scheduler failed")

        if phase == "create":
            with subtest("Verify Paperless media and Mealie SQL on the storage VM"):
                server.succeed("systemctl start mealie-db-backup.service")
                tanker.succeed(
                    "find /srv/paperless/media/documents/originals -type f -size +0c | grep -q .",
                    "gzip -t /srv/backups/mealie-db-dumps/*.sql.gz",
                    "gzip -dc /srv/backups/mealie-db-dumps/*.sql.gz | grep -F 'Integration Soup'",
                )
    # Still fail the suite, but let backup and persistence checks run first.
    if scheduler_errors:
        raise AssertionError("; ".join(scheduler_errors))
except Exception:
    # Keep useful diagnostics near the end of the SSH log. Never print env files.
    print(server.execute("docker ps -a; findmnt -t cifs; systemctl --failed")[1])
    print(
        server.execute(
            f"journalctl -b --no-pager -n 100 {units} -u internalServer-tailscale-ready "
            "-u mnt-paperless.mount -u mnt-mealie.mount -u mealie-db-backup"
        )[1]
    )
    raise
