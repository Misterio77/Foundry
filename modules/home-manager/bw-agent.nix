{
  config,
  pkgs,
  lib,
  ...
}: let
  cfg = config.services.bw-agent;
in {
  options.services.bw-agent = {
    enable = lib.mkEnableOption "the graphical-session Bitwarden agent";
    package = lib.mkPackageOption pkgs "bwctl" {};
  };

  config = lib.mkIf cfg.enable {
    home.packages = [cfg.package];
    # The session bus searches XDG_DATA_HOME, not necessarily the HM profile.
    xdg.dataFile."dbus-1/services/org.gnome.keyring.SystemPrompter.service".source = "${pkgs.gcr_3}/share/dbus-1/services/org.gnome.keyring.SystemPrompter.service";
    systemd.user.services.bw-agent = {
      Unit = {
        Description = "Single-item Bitwarden reads for the graphical session";
        PartOf = ["graphical-session.target"];
      };
      Service = {
        ExecStart = "${lib.getExe cfg.package} serve";
        ExecStopPost = "-${lib.getExe pkgs.bitwarden-cli} lock";
        Environment = ["BITWARDENCLI_APPDATA_DIR=%h/.local/share/bw-agent" "BW_NOINTERACTION=true"];
        UnsetEnvironment = ["BW_SESSION"];
        RuntimeDirectory = "bw-agent";
        RuntimeDirectoryMode = "0700";
        UMask = "0077";
        LimitCORE = 0;
        NoNewPrivileges = true;
        TimeoutStopSec = 8;
        Restart = "on-failure";
      };
      Install.WantedBy = ["graphical-session.target"];
    };
  };
}
