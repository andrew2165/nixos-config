{
  appimageTools,
  fetchurl,
  lib,
  makeDesktopItem,
}:

let
  pname = "strata-desktop";
  version = "0.2.31";
  desktopItem = makeDesktopItem {
    name = pname;
    desktopName = "Strata";
    exec = pname;
    icon = pname;
    categories = [ "Utility" ];
  };
in
appimageTools.wrapType2 (finalAttrs: {
  inherit pname version;

  src = fetchurl {
    url = "https://github.com/Niko1221/Strata/releases/download/v${version}/Strata-${version}-linux-x86_64.AppImage";
    hash = "sha256-F6MayPL8v+iVPF3Hum0RIp9YnbimanFGz6T1l1YSy8A=";
  };

  extraPkgs = pkgs: [
    pkgs.libgpg-error
    pkgs.stdenv.cc.cc.lib
  ];

  profile = ''
    export LD_LIBRARY_PATH="/run/opengl-driver/lib''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  '';

  extraInstallCommands = ''
    install -Dm444 ${desktopItem}/share/applications/${pname}.desktop \
      "$out/share/applications/${pname}.desktop"
    install -Dm444 ${finalAttrs.contents}/${pname}.png \
      "$out/share/icons/hicolor/512x512/apps/${pname}.png"
  '';

  meta = {
    description = "Desktop app for running AI models locally";
    homepage = "https://github.com/Niko1221/Strata";
    license = lib.licenses.mit;
    mainProgram = pname;
    platforms = [ "x86_64-linux" ];
  };
})
