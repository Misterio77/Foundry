{
  config,
  lib,
  ...
}: let
  font = config.fontProfiles.regular.name;
  foreground = "rgb(${lib.removePrefix "#" config.colorscheme.colors.on_surface})";
in {
  programs.hyprlock = {
    enable = true;
    settings = {
      general.hide_cursor = true;
      animations = {
        enabled = true;
        bezier = [
          "easeout,0.5,1,0.9,1"
          "easeoutback,0.34,1.22,0.65,1"
        ];
        animation = [
          "fade, 1, 3, easeout"
          "inputField, 1, 1, easeoutback"
        ];
      };
      background = {
        path = toString config.wallpaper;
        blur_passes = 4;
        brightness =
          if config.colorscheme.mode == "light"
          then 1.1
          else 0.8;
      };
      input-field = {
        size = "800, 90";
        dots_size = 0.25;
        placeholder_text = "";
        fail_text = "";
        font_color = foreground;
        font_family = font;
        position = "0, -20%";
        outline_thickness = 0;
        inner_color = "rgba(00000000)";
        check_color = "rgba(00000000)";
        fail_color = "rgba(00000000)";
      };
      label = [
        {
          text = "$TIME";
          color = foreground;
          font_family = font;
          font_size = 140;
          position = "0, 0";
          halign = "center";
          valign = "center";
        }
        {
          text = "$FAIL";
          color = foreground;
          font_family = font;
          font_size = 18;
          position = "0, -40%";
          halign = "center";
          valign = "center";
        }
      ];
    };
  };
}
