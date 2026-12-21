# Build the official Linux wheel into a local image. The wheel is pinned by
# hash and the interpreter and dependencies come from the flake lock.
{ pkgs }:
let
  python = pkgs.python313;
  anki = python.pkgs.buildPythonPackage {
    pname = "anki";
    version = "26.11";
    format = "wheel";
    src = pkgs.fetchurl {
      url = "https://files.pythonhosted.org/packages/bf/1c/378143121dcaeb21f01a0ac2fce45ae2c32eecd0b6481103886fb4b8be02/anki-26.11-cp310-abi3-manylinux_2_35_x86_64.whl";
      sha256 = "5c6b7a26edb5bf0b3abf08ffa0272e193a3e11b963f714c8cdac4b9c28205a2b";
    };
    nativeBuildInputs = [ pkgs.autoPatchelfHook ];
    buildInputs = [ pkgs.stdenv.cc.cc.lib ];
    dependencies = with python.pkgs; [
      decorator distro markdown orjson protobuf requests pysocks typing-extensions
    ];
    pythonImportsCheck = [ "anki._backend" "anki.syncserver" ];
  };
  runtime = python.withPackages (_: [ anki ]);
in
pkgs.dockerTools.buildLayeredImage {
  name = "internalserver-anki";
  tag = anki.version;
  contents = [ runtime ];
  config.Entrypoint = [ "/bin/python" "${./start.py}" ];
}
