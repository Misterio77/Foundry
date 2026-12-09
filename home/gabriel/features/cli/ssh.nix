{
  outputs,
  lib,
  config,
  osConfig,
  pkgs,
  ...
}: let
  inherit (osConfig.networking) hostName;
  configNames = lib.remove hostName (lib.unique (
    (map (n: lib.last (lib.splitString "@" n)) (builtins.attrNames outputs.homeConfigurations))
    ++ builtins.attrNames outputs.nixosConfigurations
  ));
in {
  # A PIV-backed SSH identity will be provisioned separately.
  programs.ssh = {
    enable = true;
    enableDefaultConfig = false;
    settings = {
      git = {
        header = "Match host m7.rs user git";
        ForwardAgent = true;
      };
      net = {
        header = let
          trustedHosts = ["m7.rs"] ++ lib.concatMap (host: [host "${host}.m7.rs" "${host}.ts.m7.rs"]) configNames;
        in "Match host ${lib.concatStringsSep "," trustedHosts} user ${config.home.username}";
        ForwardAgent = true;
        SetEnv.WAYLAND_DISPLAY = "wayland-waypipe";
        RemoteForward = [
          {
            bind.address = ''/%d/.waypipe/server.sock'';
            host.address = ''/%d/.waypipe/client.sock'';
          }
        ];
        ForwardX11 = true;
        ForwardX11Trusted = true;
        StreamLocalBindUnlink = "yes";
        # Reuse warm connections in the tmux picker without dialing out.
        ControlMaster = "auto";
        ControlPersist = "1m";
      };
      "*" = {
        ForwardAgent = false;
        AddKeysToAgent = "no";
        Compression = false;
        ServerAliveInterval = 0;
        ServerAliveCountMax = 3;
        HashKnownHosts = false;
        UserKnownHostsFile = "~/.ssh/known_hosts";
        ControlMaster = "no";
        ControlPath = "~/.ssh/master-%r@%n:%p";
        ControlPersist = "no";
      };
    };
  };

  systemd.user.services.waypipe-server = {
    Unit.Description = "Runs waypipe server on startup to support SSH forwarding";
    Service = {
      Type = "simple";
      ExecStartPre = "${lib.getExe' pkgs.coreutils "mkdir"} %h/.waypipe -p";
      ExecStart = "${lib.getExe (config.lib.nixGL.wrap pkgs.waypipe)} --socket %h/.waypipe/server.sock --title-prefix '[%H] ' --login-shell --display wayland-waypipe server -- ${lib.getExe' pkgs.coreutils "sleep"} infinity";
      ExecStopPost = "${pkgs.coreutils}/bin/rm -f %h/.waypipe/server.sock %t/wayland-waypipe";
    };
    Install.WantedBy = ["default.target"];
  };
}
