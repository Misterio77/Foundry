{
  lib,
  stdenvNoCC,
  fetchurl,
  xz,
  appimageTools,
  autoPatchelfHook,
  copyDesktopItems,
  makeDesktopItem,
  writeShellApplication,
  runtimeShell,
  shellcheck-minimal,
  curl,
  python3,
  SDL2,
  libglvnd,
  zlib,
}: let
  inherit (lib.importJSON ./source.json) version crc hash;
  configUrl = "https://rs.config.runescape.com/k=5/l=0/jav_config.ws?binaryType=14";
  # Unlike the plain ELF (type 4), the AppImage bundles the required OpenSSL 1.1 libraries.
  clientUrl = "https://world1.runescape.com/k=5/client?binaryType=14&fileName=rs2client.AppImage&crc=";
  extracted = appimageTools.extract {
    pname = "rs2client";
    inherit version;
    src = fetchurl {
      name = "rs2client.AppImage";
      url = clientUrl + crc;
      inherit hash;
      nativeBuildInputs = [xz];
      downloadToTemp = true;
      postFetch = ''xz -dc --format=lzma "$downloadedFile" > "$out"'';
    };
  };
in
  stdenvNoCC.mkDerivation {
    pname = "runescape";
    inherit version;
    dontUnpack = true;
    dontStrip = true;
    nativeBuildInputs = [autoPatchelfHook copyDesktopItems shellcheck-minimal];
    # The bundled SDL2 crackles. Use sdl2-compat, which loads SDL3 dynamically.
    buildInputs = [SDL2 libglvnd zlib];

    installPhase = ''
      runHook preInstall
      shellcheck -s bash "$launcherPath"
      install -Dm755 "$launcherPath" $out/bin/runescape
      install -Dm755 ${extracted}/usr/bin/rs2client $out/libexec/rs2client
      install -Dm644 -t $out/lib ${extracted}/usr/lib/lib{ssl,crypto}.so.1.1
      install -Dm644 ${extracted}/usr/share/icons/hicolor/256x256/apps/rs2client.png \
        $out/share/icons/hicolor/256x256/apps/runescape.png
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

    passAsFile = ["launcher"];
    launcher = /* bash */ ''
      #!${runtimeShell}
      set -euo pipefail

      config=$(${lib.getExe curl} -q -fsSL --proto '=https' --max-time 20 '${configUrl}')
      args=()
      crc=
      while IFS= read -r line; do
        line=''${line%$'\r'}
        if [[ $line =~ ^param=([0-9]+)=(.*)$ ]]; then
          args+=("''${BASH_REMATCH[1]}" "''${BASH_REMATCH[2]}")
        elif [[ $line == download_crc_0=* ]]; then
          crc=''${line#*=}
        fi
      done <<< "$config"

      if [[ -z $crc || ''${#args[@]} == 0 ]]; then
        echo 'Invalid RuneScape client configuration' >&2
        exit 1
      fi
      if [[ $crc != '${crc}' ]]; then
        echo 'RuneScape client update available. Run nix run .#runescape.updateScript in Foundry and rebuild.' >&2
      fi

      # Automatic video selection can crash rs2client on Wayland.
      export SDL_VIDEODRIVER=x11
      exec ${placeholder "out"}/libexec/rs2client "''${args[@]}" "$@"
    '';

    passthru.updateScript = writeShellApplication {
      name = "update-runescape";
      text = ''
        exec ${lib.getExe python3} ${./update.py} '${configUrl}' '${clientUrl}'
      '';
    };

    meta = {
      description = "Official RuneScape 3 game client";
      homepage = "https://www.runescape.com/";
      license = lib.licenses.unfree;
      mainProgram = "runescape";
      platforms = ["x86_64-linux"];
      sourceProvenance = [lib.sourceTypes.binaryNativeCode];
    };
  }
