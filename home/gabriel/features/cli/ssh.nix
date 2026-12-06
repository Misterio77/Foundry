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
  forwardedHome = host: ".ssh/gnupg-from-${host}";
  forwardedSocket = host: ".ssh/gpg-from-${host}.sock";
in {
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
        SetEnv = {
          GNUPGHOME = "${config.home.homeDirectory}/${forwardedHome hostName}";
          WAYLAND_DISPLAY = "wayland-waypipe";
        };
        RemoteForward = [
          {
            bind.address = "/%d/${forwardedSocket hostName}";
            host.address = "/%d/.gnupg-sockets/S.gpg-agent.extra";
          }
          {
            bind.address = ''/%d/.waypipe/server.sock'';
            host.address = ''/%d/.waypipe/client.sock'';
          }
        ];
        ForwardX11 = true;
        ForwardX11Trusted = true;
        StreamLocalBindUnlink = "yes";
        # Keep connections to the fleet warm after first use: speeds up
        # subsequent ssh, and lets the tmux picker enumerate a box's sessions
        # over the existing master (ssh -O check) without dialing out.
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

  systemd.user.services = {
    waypipe-server = {
      Unit.Description = "Runs waypipe server on startup to support SSH forwarding";
      Service = {
        Type = "simple";
        ExecStartPre = "${lib.getExe' pkgs.coreutils "mkdir"} %h/.waypipe -p";
        ExecStart = "${lib.getExe (config.lib.nixGL.wrap pkgs.waypipe)} --socket %h/.waypipe/server.sock --title-prefix '[%H] ' --login-shell --display wayland-waypipe server -- ${lib.getExe' pkgs.coreutils "sleep"} infinity";
        ExecStopPost = "${lib.getExe' pkgs.coreutils "rm"} -f %h/.waypipe/server.sock %t/wayland-waypipe";
      };
      Install.WantedBy = ["default.target"];
    };
    # Link /run/user/$UID/gnupg to ~/.gnupg-sockets
    # So that SSH config does not have to know the UID
    link-gnupg-sockets = {
      Unit = {
        Description = "link gnupg sockets from /run to /home";
      };
      Service = {
        Type = "oneshot";
        ExecStart = let
          gpgBin = "${config.programs.gpg.package}/bin";
          gpgConf = pkgs.writeText "forwarded-gpg.conf" ''
            no-autostart
            trust-model tofu+pgp
          '';
        in
          pkgs.writeShellScript "link-gnupg-sockets" ''
            set -eu
            umask 077
            ln -sfnT "$XDG_RUNTIME_DIR/gnupg" "$HOME/.gnupg-sockets"
            ${lib.concatMapStringsSep "\n" (host: ''
                export GNUPGHOME="$HOME/${forwardedHome host}"
                install -d -m 0700 "$GNUPGHOME"
                ln -sfnT ${gpgConf} "$GNUPGHOME/gpg.conf"
                ${gpgBin}/gpgconf --create-socketdir
                socket=$(${gpgBin}/gpgconf --list-dirs agent-socket)
                # sshd can bind the stable path even before the user manager starts.
                ln -sfnT "$HOME/${forwardedSocket host}" "$socket"
                ${gpgBin}/gpg --batch --no-autostart --quiet --import ${../../pgp.asc}
              '')
              configNames}
          '';
        ExecStop = "${pkgs.coreutils}/bin/rm -f %h/.gnupg-sockets";
        RemainAfterExit = true;
      };
      Install.WantedBy = ["default.target"];
    };
  };
}
