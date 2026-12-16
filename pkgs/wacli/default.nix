{
  lib,
  buildGo127Module,
  go_1_27,
  fetchurl,
  fetchFromGitHub,
}: let
  # Keep the standard library security fixes until nixpkgs catches up.
  go =
    if lib.versionAtLeast go_1_27.version "1.27.5"
    then go_1_27
    else
      go_1_27.overrideAttrs (finalAttrs: _: {
        version = "1.27.5";
        src = fetchurl {
          url = "https://go.dev/dl/go${finalAttrs.version}.src.tar.gz";
          hash = "sha256-cri6xmlmaxpycG8HA7q/iTbzFhg6/UzcR5rbKlmzR3k=";
        };
      });
in
  (buildGo127Module.override {inherit go;}) (finalAttrs: {
    pname = "wacli";
    version = "0.28.0-unstable-2026-12-12";

    src = fetchFromGitHub {
      owner = "openclaw";
      repo = "wacli";
      rev = "78c5713a5283f366122e1a1aa810e72eb99b05b2";
      hash = "sha256-L98L8xVse4Sp5S7faxHSVfWSttkzj/zo20qFY8NMvEo=";
    };
    vendorHash = "sha256-3YogpfapXZu/175W5CRtqw4rNzAPbsRUD7QetqwY7WE=";

    subPackages = ["cmd/wacli" "internal/..."];
    tags = ["sqlite_fts5"];
    ldflags = ["-s" "-w" "-X main.version=${finalAttrs.version}"];

    meta = {
      description = "Command-line WhatsApp client with local message search";
      homepage = "https://github.com/openclaw/wacli";
      license = lib.licenses.mit;
      platforms = ["x86_64-linux" "aarch64-linux"];
      mainProgram = "wacli";
    };
  })
