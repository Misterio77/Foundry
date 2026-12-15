{
  lib,
  stdenvNoCC,
  fetchurl,
  buildFHSEnv,
  copyDesktopItems,
  appimageTools,
  alsa-lib,
  at-spi2-core,
  makeDesktopItem,
  makeWrapper,
  cairo,
  gdk-pixbuf,
  glib,
  libcap,
  libglvnd,
  libnotify,
  libpulseaudio,
  libsecret,
  libsm,
  libx11,
  libxcomposite,
  libxcursor,
  libxdamage,
  libxext,
  libxfixes,
  libxi,
  libxinerama,
  libxkbcommon,
  libxrandr,
  libxrender,
  libxxf86vm,
  pango,
  SDL2,
  sdl3,
  wayland,
  zlib,
}: let
  version = "unstable-2026-12-11";
  extracted = appimageTools.extract {
    pname = "runescape";
    inherit version;
    src = fetchurl {
      url = "https://files.publishing.production.jxp.jagex.com/v2/games/linux/x86_64/RuneScape.AppImage";
      hash = "sha256-7WCAOgnEijCpT3GfQsF4gqwLoVnHHfdIZ2O2ZfgdAOo=";
    };
  };

  client = stdenvNoCC.mkDerivation {
    pname = "runescape-unwrapped";
    inherit version;
    dontUnpack = true;

    nativeBuildInputs = [
      copyDesktopItems
      makeWrapper
    ];

    installPhase = ''
      runHook preInstall

      mkdir -p $out/share
      ln -s ${extracted}/usr/share/icons $out/share/icons

      # The launcher downloads a second AppImage (rs2client) whose bundled SDL2 crackles.
      makeWrapper ${extracted}/usr/bin/runescape $out/bin/runescape \
        --set APPIMAGE_EXTRACT_AND_RUN 1 \
        --prefix LD_LIBRARY_PATH : ${lib.getLib SDL2}/lib \
        --add-flags "--configURI https://www.runescape.com/k=5/l=0/jav_config.ws" \
        --set SDL_VIDEODRIVER x11 \
        --set SDL_VIDEO_X11_WMCLASS RuneScape \
        --set PULSE_LATENCY_MSEC 100 \
        --set PULSE_PROP_OVERRIDE "application.name='RuneScape' application.icon_name='runescape' media.role='game'" \
        --unset XMODIFIERS

      runHook postInstall
    '';

    desktopItems = [
      (makeDesktopItem {
        name = "runescape";
        desktopName = "RuneScape";
        comment = "Play RuneScape 3";
        exec = "runescape";
        icon = "runescape";
        categories = ["Game"];
      })
    ];
  };
in
  buildFHSEnv {
    pname = "runescape";
    inherit version;

    targetPkgs = _: [
      client
      alsa-lib
      cairo
      gdk-pixbuf
      glib
      at-spi2-core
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

    runScript = "runescape";

    extraInstallCommands = ''
      ln -s ${client}/share -T $out/share
    '';

    meta = {
      description = "Official RuneScape 3 game client";
      homepage = "https://www.runescape.com/";
      license = lib.licenses.unfree;
      mainProgram = "runescape";
      platforms = ["x86_64-linux"];
      sourceProvenance = [lib.sourceTypes.binaryNativeCode];
    };
  }
