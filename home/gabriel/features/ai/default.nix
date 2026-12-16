{pkgs, ...}: {
  imports = [
    ./hax
    ./pi
  ];

  home.packages = [
    pkgs.python3
    pkgs.python3Packages.trafilatura
    pkgs.wacli
  ];

  home.persistence."/persist".directories = [
    {
      directory = ".local/state/wacli";
      mode = "0700";
    }
  ];
}
