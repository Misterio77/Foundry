{
  lib,
  callPackage,
  python3Packages,
  bitwarden-cli,
  libnotify,
  installShellFiles,
  pinentry-gnome3,
  wofi,
  wl-clipboard,
  wtype,
}: let
  worker = callPackage ./private-worker.nix {};
in
  python3Packages.buildPythonApplication {
    pname = "bwctl";
    version = "0.1.0";
    src = ./.;
    pyproject = true;
    build-system = [python3Packages.setuptools];
    dependencies = with python3Packages; [click cryptography fido2];
    nativeBuildInputs = [installShellFiles];
    nativeCheckInputs = [python3Packages.pytestCheckHook worker];
    makeWrapperArgs = ["--prefix" "PATH" ":" (lib.makeBinPath [worker bitwarden-cli libnotify pinentry-gnome3 wofi wl-clipboard wtype])];
    postFixup = ''
      for shell in bash zsh fish; do
        _BWCTL_COMPLETE="''${shell}_source" "$out/bin/bwctl" > "completion.$shell"
        installShellCompletion --cmd bwctl "--$shell" "completion.$shell"
      done
    '';
    meta.mainProgram = "bwctl";
  }
