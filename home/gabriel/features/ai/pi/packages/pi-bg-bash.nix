{pkgs, ...}: let
  version = "0.2.1";
  piBgBash = pkgs.buildPiPackage {
    pname = "pi-bg-bash";
    inherit version;
    src = pkgs.fetchzip {
      url = "https://registry.npmjs.org/@stagefright5/pi-bg-bash/-/pi-bg-bash-${version}.tgz";
      hash = "sha256-zbJi3Qk84aWHJHkrgPlnKKr95o3cw8M8ndjnlLyMDw4=";
    };
    dontNpmInstall = true;
  };
in {
  programs.pi-coding-agent.settings.packages = [piBgBash];
}
