{
  config,
  pkgs,
  ...
}: let
  repoRoot = "/srv/git";
  lfsHost = "git-lfs@taygeta.m7.rs";
  publicMarker = "git-public-export-ok";
  tailnetMarker = "git-tailnet-export-ok";
  publicOnly = pkgs.writeShellScript "git-daemon-public-only" ''
    [[ $1 == upload-pack && -f "$2/${publicMarker}" && ! -L "$2/${publicMarker}" && ! -e "$2/${tailnetMarker}" ]]
  '';
  # Serve the dumb HTTP protocol, not arbitrary files from a bare repository.
  gitFiles = "(HEAD|info/refs|objects/(info/packs|[0-9a-f][0-9a-f]/[0-9a-f]+|pack/pack-[0-9a-f]+\\.(idx|pack)))";
  postReceiveHook = pkgs.writeShellApplication {
    name = "post-receive";
    runtimeInputs = [pkgs.coreutils pkgs.git pkgs.git-lfs pkgs.openssh];
    text = ''
      mirror_lfs() (
        remote=$1
        # Even an LFS dry run can open SSH connections and prompt for a key touch.
        mapfile -t refs < <(git rev-parse --branches --tags)
        (( ''${#refs[@]} )) || exit 0
        mapfile -t exclude < <(git rev-parse --not --remotes="$remote")
        range=("''${refs[@]}" "''${exclude[@]}")
        [[ -n $(git log -1 -m --format=%H -G '^oid sha256:' "''${range[@]}" --) ]] || exit 0

        # Use the server's endpoints, not a .lfsconfig supplied by the push.
        primary="${lfsHost}:''${PWD##*/}"
        target=$(git remote get-url --push "$remote") || exit 1
        case $target in
          http://*|https://*) target="''${target%/}/info/lfs" ;;
        esac
        cache=$(mktemp -d) || exit 1
        trap 'rm -rf "$cache"' EXIT
        # The caller checks our status, so errexit doesn't apply here.
        git -c lfs.storage="$cache" -c lfs.url="$primary" -c lfs.sshtransfer=always \
          -c lfs.concurrenttransfers=1 lfs fetch --all "$primary" "''${range[@]}" || exit 1
        git -c lfs.storage="$cache" -c lfs.pushurl="$target" lfs push "$remote" "''${refs[@]}"
      )

      for ((i = 0; i < ''${GIT_PUSH_OPTION_COUNT:-0}; i++)); do
        optionName="GIT_PUSH_OPTION_$i"
        if [[ ''${!optionName-} == "nopush" ]]; then
          echo "Skipping mirrors"
          exit 0
        fi
      done

      mapfile -t remotes < <(git config --get-all mirror.pushRemote)
      (( ''${#remotes[@]} )) || exit 0

      if [[ ! -S ''${SSH_AUTH_SOCK:-} ]]; then
        echo >&2 "Cannot mirror: no forwarded SSH agent"
        exit 1
      fi

      export GIT_SSH_COMMAND='ssh -o BatchMode=yes'
      status=0
      for remote in "''${remotes[@]}"; do
        echo "Mirroring to $remote"
        if ! mirror_lfs "$remote"; then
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
  lfsRelay = pkgs.writeShellApplication {
    name = "git-lfs-transfer";
    runtimeInputs = [pkgs.openssh];
    text = ''
      [[ $# == 2 ]] || exit 1
      repo=''${1#${repoRoot}/}
      [[ $repo =~ ^[a-zA-Z0-9_-][a-zA-Z0-9._-]*\.git$ && $2 =~ ^(upload|download)$ ]] || exit 1
      [[ -f ${repoRoot}/$repo/HEAD ]] || exit 1
      if [[ ! -S ''${SSH_AUTH_SOCK:-} ]]; then
        echo >&2 "LFS on Taygeta requires a forwarded SSH agent"
        exit 1
      fi
      exec ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes ${lfsHost} "$repo" "$2"
    '';
  };
  gitConfig = pkgs.writeText "gitconfig" ''
    [core]
      hooksPath = ${postReceiveHook}/bin
    [receive]
      advertisePushOptions = true
      # Keep dumb HTTP metadata current without a post-update hook.
      updateServerInfo = true
  '';
in {
  services.borgbackup.jobs.alcyone.paths = [repoRoot];

  services.gitDaemon = {
    enable = true;
    basePath = repoRoot;
    # The hook replaces Git's built-in git-daemon-export-ok check.
    exportAll = true;
    options = "--forbid-override=receive-pack --access-hook=${publicOnly}";
  };
  networking.firewall.allowedTCPPorts = [config.services.gitDaemon.port];

  services.nginx.virtualHosts."git.m7.rs" = {
    forceSSL = true;
    enableACME = true;
    locations = {
      "/".return = 404;
      "~ ^/(?<repo>[a-zA-Z0-9_-][a-zA-Z0-9._-]*\\.git)/${gitFiles}$" = {
        root = repoRoot;
        extraConfig = ''
          disable_symlinks on from=${repoRoot};
          error_page 403 = @tailnet;
          if (-f ${repoRoot}/$repo/${tailnetMarker}) { return 403; }
          if (!-f ${repoRoot}/$repo/${publicMarker}) { return 404; }
          add_header Access-Control-Allow-Origin "*";
          try_files $uri =404;
        '';
      };
      "@tailnet" = {
        root = repoRoot;
        extraConfig = ''
          disable_symlinks on from=${repoRoot};
          allow 127.0.0.1;
          allow ::1;
          allow ${config.services.headscale.settings.prefixes.v4};
          allow ${config.services.headscale.settings.prefixes.v6};
          deny all;
          try_files $uri =404;
        '';
      };
    };
  };

  users = {
    users.git = {
      home = repoRoot;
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
    ${repoRoot}.d = {
      user = config.users.users.git.name;
      group = config.users.users.git.group;
      mode = "0755";
    };
    "${repoRoot}/.gitconfig"."L+" = {
      user = config.users.users.git.name;
      group = config.users.users.git.group;
      argument = "${gitConfig}";
    };
  };
}
