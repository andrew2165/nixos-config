{ lib, pkgs, ... }:
let
  # These values are public test data. No production age identity is loaded.
  fixtures = {
    "/run/agenix/anki-sync-password" = "Anki-VM-Only-Password-1234";
    "/run/test-smb" = ''
      username=fixture
      password=test-only
    '';
    "/etc/mealie/mealie/.env" = ''
      DB_ENGINE=postgres
      POSTGRES_SERVER=postgres
      POSTGRES_PORT=5432
      POSTGRES_USER=mealie
      POSTGRES_PASSWORD=test-only
      POSTGRES_DB=mealie
      BASE_URL=http://100.122.79.75:9925
    '';
    "/etc/mealie/postgres/.env" = ''
      POSTGRES_USER=mealie
      POSTGRES_PASSWORD=test-only
      POSTGRES_DB=mealie
    '';
    "/etc/paperless/docker-compose.env" = ''
      POSTGRES_PASSWORD=test-only
      PAPERLESS_DBPASS=test-only
      PAPERLESS_SECRET_KEY=paperless-integration-fixture-only
      PAPERLESS_ADMIN_USER=fixture
      PAPERLESS_ADMIN_PASSWORD=Paperless-Test-Only-123
      PAPERLESS_OCR_LANGUAGE=eng
      PAPERLESS_CONSUMER_POLLING=5
    '';
    "/etc/planka/.env" = ''
      SECRET_KEY=planka-integration-test-only-never-use-in-production
    '';
    "/etc/planka/postgres-password" = "test-only";
    "/run/agenix/planka-bootstrap-env" = ''
      DEFAULT_ADMIN_EMAIL=fixture@example.com
      DEFAULT_ADMIN_PASSWORD=Planka-Test-Only-123
      DEFAULT_ADMIN_NAME=Fixture
      DEFAULT_ADMIN_USERNAME=fixture
    '';
    "/etc/pocket-id/.env" = ''
      APP_URL=http://pocket-id.test:1411
      ENCRYPTION_KEY=0123456789abcdef0123456789abcdef
      STATIC_API_KEY=pocket-integration-test-only
      TRUST_PROXY=false
    '';
  };
in
{
  # Accept the host's age declarations without importing the decryptor.
  options.age.secrets = lib.mkOption { type = lib.types.lazyAttrsOf lib.types.attrs; };
  config = {
    age.secrets.tanker-mealie-smb-pswd.path = "/run/test-smb";
    age.secrets.tanker-paperless-smb-pswd.path = "/run/test-smb";
    age.secrets.mealie-backup-py.path = "/dev/null";

    # Mirror the existing writable host directories and file-backed
    # Planka secret. Docker bind mounts need real files with the right UID.
    system.activationScripts.testCredentials = {
      deps = [ "etc" "users" ];
      text = ''
        install -d -o 1000 -g 100 /home/andrew/pocket-id/data /home/andrew/mealie/data
        ${lib.concatStringsSep "\n" (lib.mapAttrsToList (path: contents: ''
          install -D -m 0400 ${pkgs.writeText "fixture" contents} ${path}
        '') fixtures)}
        chown 1000:100 /etc/planka/postgres-password
        chgrp 38080 /run/agenix/anki-sync-password
        chmod 0440 /run/agenix/anki-sync-password
      '';
    };
  };
}
