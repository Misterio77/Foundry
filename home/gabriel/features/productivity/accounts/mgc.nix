{
  config,
  lib,
  pkgs,
  ...
}: let
  realName = "Gabriel Fontes";
  address = "${lib.toLower (lib.replaceString " " "." realName)}@magalu.cloud";
  oama = lib.getExe config.programs.oama.package;
  flock = lib.getExe' pkgs.util-linux "flock";
  accessTokenCommand = ''${flock} "$XDG_RUNTIME_DIR/oama-mgc.lock" ${oama} access ${address}'';
in {
  accounts.calendar.accounts.mgc = {
    primaryCollection = address;
    khal = {
      enable = true;
      addresses = [address];
      type = "discover";
    };
    remote.type = "google_calendar";
    vdirsyncer = {
      enable = true;
      metadata = ["color" "displayname"];
      collections = ["from a" "from b"];
      tokenCommand = [pkgs.runtimeShell "-c" accessTokenCommand];
    };
  };
}
