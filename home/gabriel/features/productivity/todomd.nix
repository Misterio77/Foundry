{
  config,
  lib,
  pkgs,
  ...
}: let
  systemctl = lib.getExe' pkgs.systemd "systemctl";
  toml = pkgs.formats.toml {};
in {
  home.packages = [pkgs.todomd];

  xdg.configFile."todomd/config.toml".source = toml.generate "todomd-config.toml" {
    calendar_roots = lib.mapAttrsToList (_: c: c.local.path) config.accounts.calendar.accounts;
    default_view = "lists";
    views = {
      lists = {
        group_by = ["list"];
        sort_by = ["completed" "completed-at" "deferred" "smart" "summary"];
      };
      priority = {
        group_by = ["priority"];
        sort_by = ["completed" "completed-at" "deferred" "due" "list" "summary"];
      };
      focus = {
        group_by = ["deferred" "due-window"];
        sort_by = ["completed" "completed-at" "smart" "list" "summary"];
      };
      agenda = {
        group_by = ["due"];
        sort_by = ["completed" "completed-at" "deferred" "priority" "list" "summary"];
      };
    };
    hooks.after_apply = [systemctl "--user" "start" "vdirsyncer-calendar_personal.service"];
  };
}
