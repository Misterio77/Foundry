{
  inputs,
  pkgs,
}: let
  runescapePkgs = import inputs.nixpkgs-runescape {
    inherit (pkgs.stdenv.hostPlatform) system;
    config.permittedInsecurePackages = ["openssl-1.1.1w"];
  };
in {
  # Packages with an actual (external) source
  codex-imagegen-cli = pkgs.callPackage ./codex-imagegen-cli {};
  jj-hunk-tool = pkgs.callPackage ./jj-hunk-tool {};
  jellyfin-oidc = pkgs.callPackage ./jellyfin-oidc {};
  seerr-oidc = pkgs.callPackage ./seerr-oidc {};
  robohash = pkgs.callPackage ./robohash {};
  jellyfin-web-foundry = pkgs.callPackage ./jellyfin-web {};
  hax = pkgs.callPackage ./hax {};
  lichii = pkgs.callPackage ./lichii {};
  runelite-hd = pkgs.callPackage ./runelite-hd {};
  sekiro-fps-unlock-and-more-native = pkgs.callPackage ./sekiro-fps-unlock-and-more-native {};
  materia-theme = pkgs.callPackage ./materia-theme {};
  hyprbars = pkgs.callPackage ./hyprbars {};
  runescape = pkgs.callPackage ./runescape {
    inherit (runescapePkgs) gtk2 openssl_1_1;
  };

  # Foundry projects
  website = pkgs.callPackage ../projects/website {};
  runelite-query = pkgs.callPackage ../projects/runelite-query {};
  gtkhal = pkgs.callPackage ../projects/gtkhal {};
  todomd = pkgs.callPackage ../projects/todomd {};
  tree-sitter-todomd = pkgs.callPackage ../projects/todomd/tree-sitter {};
  screenshare-server = pkgs.callPackage ../projects/screenshare/server {};
  share-audio = pkgs.callPackage ../projects/screenshare/share-audio {};

  # Personal scripts
  web-search = pkgs.callPackage ./web-search {};
  bwctl = pkgs.callPackage ./bwctl {};
  tmux-picker = pkgs.callPackage ./tmux-picker {};
  xpo = pkgs.callPackage ./xpo {};
  clip-notify = pkgs.callPackage ./clip-notify {};
  clip-unwrap = pkgs.callPackage ./clip-unwrap {};
  overleaf-sync = pkgs.callPackage ./overleaf-sync {};

  # My slightly customized plymouth theme, just makes the blue outline white
  plymouth-spinner-monochrome = pkgs.callPackage ./plymouth-spinner-monochrome {};

  # Wallpapers
  # Expose as a single package, that also has passthru attributes for the individual ones
  wallpapers = let
    collection = import ./wallpapers {inherit pkgs;};
    combined = pkgs.linkFarmFromDrvs "wallpapers" (pkgs.lib.attrValues collection);
  in
    combined // collection;
}
