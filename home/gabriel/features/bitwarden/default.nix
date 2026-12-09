{
  config,
  pkgs,
  lib,
  ...
}: let
  agent = config.services.bw-agent;
  overleafCredential = pkgs.writeShellScript "git-overleaf-credential" ''
    [[ "$1" == get ]] || exit 0
    token=$(${lib.getExe agent.package} get notes git.overleaf.com) || exit 1
    [[ -n "$token" && "$token" != *$'\n'* && "$token" != *$'\r'* ]] || exit 1
    printf 'username=git\npassword=%s\n' "$token"
  '';
in {
  services.bw-agent.enable = true;
  home.packages = [pkgs.bitwarden-cli];
  home.persistence."/persist".directories =
    [".config/Bitwarden CLI"] ++ lib.optional agent.enable ".local/share/bw-agent";
  programs.git.settings.credential."https://git.overleaf.com".helper = lib.mkIf agent.enable "${overleafCredential}";
}
