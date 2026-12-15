{
  lib,
  fetchurl,
  buildFHSEnv,
  appimageTools,
  makeDesktopItem,
  SDL2,
}: let
  pname = "runescape";
  version = "unstable-2026-12-11";
  extracted = appimageTools.extract {
    inherit pname version;
    src = fetchurl {
      url = "https://files.publishing.production.jxp.jagex.com/v2/games/linux/x86_64/RuneScape.AppImage";
      hash = "sha256-7WCAOgnEijCpT3GfQsF4gqwLoVnHHfdIZ2O2ZfgdAOo=";
    };
  };
  desktopItem = makeDesktopItem {
    name = pname;
    desktopName = "RuneScape";
    comment = "Play RuneScape 3";
    exec = pname;
    icon = pname;
    categories = ["Game"];
  };
in
  buildFHSEnv {
    inherit pname version;

    targetPkgs = pkgs:
      with pkgs; [
        alsa-lib
        at-spi2-core
        cairo
        gdk-pixbuf
        glib
        libcap
        libglvnd
        libnotify
        libpulseaudio
        libsecret
        libsm
        libx11
        libxcomposite
        libxcursor
        libxdamage
        libxext
        libxfixes
        libxi
        libxinerama
        libxkbcommon
        libxrandr
        libxrender
        libxxf86vm
        pango
        SDL2
        sdl3
        wayland
        zlib
      ];

    profile = ''
      # The launcher downloads a second AppImage (rs2client) whose bundled SDL2 crackles.
      export APPIMAGE_EXTRACT_AND_RUN=1
      export LD_LIBRARY_PATH="${lib.getLib SDL2}/lib''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
      export SDL_VIDEODRIVER=x11
      export SDL_VIDEO_X11_WMCLASS=RuneScape
      export PULSE_LATENCY_MSEC=100
      export PULSE_PROP_OVERRIDE="application.name='RuneScape' application.icon_name='runescape' media.role='game'"
      unset XMODIFIERS
    '';

    runScript = "${extracted}/usr/bin/runescape --configURI https://www.runescape.com/k=5/l=0/jav_config.ws";

    extraInstallCommands = ''
      mkdir -p $out/share
      ln -s ${extracted}/usr/share/icons $out/share/icons
      ln -s ${desktopItem}/share/applications $out/share/applications
    '';

    meta = {
      description = "Official RuneScape 3 game client";
      homepage = "https://www.runescape.com/";
      license = lib.licenses.unfree;
      mainProgram = pname;
      platforms = ["x86_64-linux"];
      sourceProvenance = [lib.sourceTypes.binaryNativeCode];
    };
  }
