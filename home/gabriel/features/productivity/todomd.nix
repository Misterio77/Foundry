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
    default_view = "default";
    views = {
      default = {
        group_by = ["list"];
        sort_by = ["completed" "completed-at" "priority" "due" "summary"];
      };
      priority = {
        group_by = ["priority"];
        sort_by = ["completed" "completed-at" "due" "list" "summary"];
      };
      agenda = {
        group_by = ["due"];
        sort_by = ["completed" "completed-at" "priority" "list" "summary"];
      };
      chronological = {
        group_by = [];
        sort_by = ["completed" "modified-at" "summary"];
      };
    };
    hooks.after_apply = [systemctl "--user" "start" "vdirsyncer-calendar_personal.service"];
  };
}
