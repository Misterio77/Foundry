{pkgs, ...}: {
  imports = [
    ./global
    ./features/desktop/hyprland
    ./features/desktop/wireless
    ./features/rgb
    ./features/productivity
    ./features/productivity/accounts/personal.nix
    ./features/productivity/accounts/usp.nix
    ./features/productivity/accounts/mgc.nix
    ./features/bitwarden
    ./features/cli/piv-agent.nix
    ./features/games
    ./features/ai
  ];

  accounts = {
    email.accounts.personal.primary = true;
    calendar.accounts.personal.primary = true;
  };

  # Periwinkle (280°)
  wallpaper = pkgs.wallpapers.deer-lunar-fantasy;

  services.kanshi.settings = [
    {
      profile.outputs = [
        {
          criteria = "LG Electronics LG ULTRAWIDE 0x01010101";
          mode = "2560x1080@60Hz";
          position = "-4480,0";
          scale = 1.0;
        }
        {
          criteria = "LG Electronics LG FULL HD 211AZDB4S394";
          mode = "1920x1080@60Hz";
          position = "-1920,0";
          scale = 1.0;
        }
        {
          criteria = "eDP-1";
          mode = "2880x1920@120Hz";
          position = "0,0";
          scale = 2.0;
        }
      ];
    }
  ];
}
