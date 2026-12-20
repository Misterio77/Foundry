{
  config,
  lib,
  pkgs,
  ...
}: let
  cfg = config.services.feeder-monitor;
  schedule = (pkgs.formats.toml {}).generate "schedule.toml" {
    meal = lib.mapAttrsToList (time: portions: {inherit time portions;}) cfg.meals;
  };
in {
  options.services.feeder-monitor = {
    enable = lib.mkEnableOption "Tuya feeder monitoring";
    package = lib.mkPackageOption pkgs "feeder-monitor" {};
    address = lib.mkOption {
      type = lib.types.str;
      description = "LAN address of the Tuya 3.5 feeder.";
    };
    credentialsFile = lib.mkOption {
      type = lib.types.path;
      description = "Runtime JSON file containing device_id and local_key.";
    };
    meals = lib.mkOption {
      type = lib.types.attrsOf (lib.types.ints.between 1 40);
      description = "Expected daily portions by local HH:MM. This never programs the feeder.";
    };
    listenAddress = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
    };
    port = lib.mkOption {
      type = lib.types.port;
      default = 9817;
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.meals != {} && lib.all (t: builtins.match "([01][0-9]|2[0-3]):[0-5][0-9]" t != null) (lib.attrNames cfg.meals);
        message = "services.feeder-monitor.meals requires daily meal times in HH:MM format";
      }
    ];
    users.groups.feeder-monitor = {};
    users.users.feeder-monitor = {
      isSystemUser = true;
      group = "feeder-monitor";
    };
    systemd.services.feeder-monitor = {
      description = "Tuya feeder event monitor and Prometheus exporter";
      wantedBy = ["multi-user.target"];
      after = ["network.target"];
      serviceConfig = {
        User = "feeder-monitor";
        Group = "feeder-monitor";
        LoadCredential = "feeder:${cfg.credentialsFile}";
        StateDirectory = "feeder-monitor";
        StateDirectoryMode = "0700";
        ExecStart = lib.escapeShellArgs [
          (lib.getExe cfg.package)
          "--address"
          cfg.address
          "--credentials"
          "%d/feeder"
          "--database"
          "%S/feeder-monitor/events.sqlite"
          "--schedule"
          schedule
          "--listen"
          cfg.listenAddress
          "--port"
          (toString cfg.port)
        ];
        Restart = "always";
        RestartSec = 5;
        NoNewPrivileges = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        PrivateTmp = true;
        PrivateDevices = true;
        RestrictAddressFamilies = ["AF_INET" "AF_INET6" "AF_UNIX"];
      };
    };
  };
}
