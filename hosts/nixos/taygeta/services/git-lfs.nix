{
  config,
  lib,
  pkgs,
  ...
}: let
  storage = "/srv/git-lfs";
  transfer = pkgs.writeShellApplication {
    name = "serve-git-lfs";
    runtimeInputs = [pkgs.coreutils pkgs.util-linux pkgs.git pkgs.git-lfs-transfer];
    text = ''
      pattern='^([a-zA-Z0-9_-][a-zA-Z0-9._-]*\.git) (upload|download)$'
      # The relay sends just the arguments; Git LFS itself includes the command.
      request=''${SSH_ORIGINAL_COMMAND:-}
      [[ ''${request#git-lfs-transfer } =~ $pattern ]] || exit 1
      repo=''${BASH_REMATCH[1]}
      op=''${BASH_REMATCH[2]}
      cd ${storage}
      mountpoint -q /srv || exit 1
      umask 077
      mkdir -p -- "./$repo"
      exec git-lfs-transfer "./$repo" "$op"
    '';
  };
in {
  users.groups.git-lfs = {};
  users.users.git-lfs = {
    isSystemUser = true;
    group = "git-lfs";
    shell = pkgs.bash;
    openssh.authorizedKeys.keys = config.users.users.gabriel.openssh.authorizedKeys.keys;
  };
  services.openssh.extraConfig = ''
    Match User git-lfs
      ForceCommand ${transfer}/bin/serve-git-lfs
      DisableForwarding yes
      PermitTTY no
    Match all
  '';
  systemd.tmpfiles.settings.git-lfs.${storage}.d = {
    user = "git-lfs";
    group = "git-lfs";
    mode = "0700";
  };

  sops.secrets = {
    git-lfs-borg-ssh-key = {
      sopsFile = ../secrets.yaml;
      mode = "0400";
    };
    git-lfs-borg-passphrase.sopsFile = ../secrets.yaml;
  };

  services.borgbackup.jobs.git-lfs = {
    paths = [storage];
    repo = "borg-taygeta@merope.m7.rs:.";
    doInit = true;
    encryption = {
      mode = "repokey-blake2";
      passCommand = "${lib.getExe' pkgs.coreutils "cat"} ${config.sops.secrets.git-lfs-borg-passphrase.path}";
    };
    environment.BORG_RSH = "ssh -i ${config.sops.secrets.git-lfs-borg-ssh-key.path} -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o BatchMode=yes";
    compression = "auto,zstd";
    startAt = "*-*-* 04:45:00";
    persistentTimer = true;
    prune.keep = {
      daily = 7;
      weekly = 4;
      monthly = 6;
    };
  };

  systemd.services.borgbackup-job-git-lfs.unitConfig.RequiresMountsFor = ["/srv"];
}
