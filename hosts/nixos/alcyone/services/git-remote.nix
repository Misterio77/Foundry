{
  config,
  pkgs,
  ...
}: let
  lfsHost = "git-lfs@taygeta.m7.rs";
  mirrorLfs = pkgs.writeShellApplication {
    name = "mirror-lfs";
    runtimeInputs = [pkgs.coreutils pkgs.git pkgs.git-lfs pkgs.openssh];
    text = ''
      remote=$1
      # Even an LFS dry run can open SSH connections and prompt for a key touch.
      mapfile -t refs < <(git rev-parse --branches --tags)
      (( ''${#refs[@]} )) || exit 0
      mapfile -t exclude < <(git rev-parse --not --remotes="$remote")
      range=("''${refs[@]}" "''${exclude[@]}")
      [[ -n $(git log -1 -m --format=%H -G '^oid sha256:' "''${range[@]}" --) ]] || exit 0

      # Use the server's endpoints, not a .lfsconfig supplied by the push.
      primary="${lfsHost}:$(basename "$PWD")"
      target=$(git remote get-url --push "$remote")
      case $target in
        http://*|https://*) target="''${target%/}/info/lfs" ;;
      esac
      cache=$(mktemp -d)
      trap 'rm -rf "$cache"' EXIT
      git -c lfs.storage="$cache" -c lfs.url="$primary" -c lfs.sshtransfer=always \
        -c lfs.concurrenttransfers=1 lfs fetch --all "$primary" "''${range[@]}"
      git -c lfs.storage="$cache" -c lfs.pushurl="$target" lfs push "$remote" "''${refs[@]}"
    '';
  };
  postReceiveHook = pkgs.writeShellApplication {
    name = "post-receive";
    runtimeInputs = [
      pkgs.git
      pkgs.openssh
    ];
    text = ''
      for ((i = 0; i < ''${GIT_PUSH_OPTION_COUNT:-0}; i++)); do
        optionName="GIT_PUSH_OPTION_$i"
        if [[ ''${!optionName-} == "nopush" ]]; then
          echo "Skipping mirrors"
          exit 0
        fi
      done

      mapfile -t remotes < <(git config --get-all mirror.pushRemote)

      if (( ''${#remotes[@]} == 0 )); then
        exit 0
      fi

      if [[ ! -S ''${SSH_AUTH_SOCK:-} ]]; then
        echo >&2 "Cannot mirror: no forwarded SSH agent"
        exit 1
      fi

      export GIT_SSH_COMMAND='ssh -o BatchMode=yes'
      status=0
      for remote in "''${remotes[@]}"; do
        echo "Mirroring to $remote"
        if ! ${mirrorLfs}/bin/mirror-lfs "$remote"; then
          echo >&2 "LFS mirror failed for $remote; retry with git lfs push --all from a complete clone"
          status=1
        fi
        git push --prune "$remote" \
          '+refs/heads/*:refs/heads/*' \
          '+refs/tags/*:refs/tags/*' || status=1
      done

      exit "$status"
    '';
  };
  # Refresh info/refs and objects/info/packs, so repos are fetchable and
  # browsable over dumb HTTP
  postUpdateHook = pkgs.writeShellApplication {
    name = "post-update";
    runtimeInputs = [pkgs.git];
    text = ''
      exec git update-server-info
    '';
  };
  gitHooks = pkgs.linkFarm "git-server-hooks" [
    {
      name = "post-receive";
      path = "${postReceiveHook}/bin/post-receive";
    }
    {
      name = "post-update";
      path = "${postUpdateHook}/bin/post-update";
    }
  ];
  lfsRelay = pkgs.writeShellApplication {
    name = "git-lfs-transfer";
    runtimeInputs = [pkgs.openssh];
    text = ''
      [[ $# == 2 ]] || exit 1
      repo=''${1#/srv/git/}
      [[ $repo =~ ^[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.git$ && $2 =~ ^(upload|download)$ ]] || exit 1
      [[ -f /srv/git/$repo/HEAD ]] || exit 1
      if [[ ! -S ''${SSH_AUTH_SOCK:-} ]]; then
        echo >&2 "LFS on Taygeta requires a forwarded SSH agent"
        exit 1
      fi
      exec ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes ${lfsHost} "$repo" "$2"
    '';
  };
  gitConfig = pkgs.writeText "gitconfig" ''
    [core]
      hooksPath = ${gitHooks}
    [receive]
      advertisePushOptions = true
  '';
in {
  services.borgbackup.jobs.alcyone.paths = ["/srv/git"];

  services.gitDaemon = {
    enable = true;
    basePath = "/srv/git";
  };
  networking.firewall.allowedTCPPorts = [9418];

  # Dumb HTTP protocol: just plain static files, so things like browsegit work.
  # Only repos marked with git-daemon-export-ok are served, same as gitDaemon.
  services.nginx.virtualHosts."git.m7.rs" = {
    forceSSL = true;
    enableACME = true;
    root = "/srv/git";
    locations."~ ^/(?<repo>[^/]+\\.git)(?<repoPath>/.*)$".extraConfig = ''
      if (!-f /srv/git/$repo/git-daemon-export-ok) {
        return 404;
      }
      add_header Access-Control-Allow-Origin "*" always;
      try_files /$repo$repoPath =404;
    '';
  };

  users = {
    users.git = {
      home = "/srv/git";
      createHome = true;
      homeMode = "755";
      isSystemUser = true;
      shell = "${pkgs.bash}/bin/bash";
      group = "git";
      packages = [pkgs.git lfsRelay];
      openssh.authorizedKeys.keys = config.users.users.gabriel.openssh.authorizedKeys.keys;
    };
    groups.git = {};
  };

  systemd.tmpfiles.settings.srv-git = {
    "/srv/git".d = {
      user = config.users.users.git.name;
      group = config.users.users.git.group;
      mode = "0755";
    };
    "/srv/git/.gitconfig"."L+" = {
      user = config.users.users.git.name;
      group = config.users.users.git.group;
      argument = "${gitConfig}";
    };
  };
}
