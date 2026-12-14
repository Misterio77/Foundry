{
  lib,
  osConfig ? {},
  pkgs,
  ...
}: let
  openrouterKeyPath = osConfig.sops.secrets.openrouter_api_key.path or null;
  customExtensions = pkgs.buildPiPackage {
    pname = "extensions";
    version = "unstable";
    src = ./extensions;
    npmDeps = pkgs.importNpmLock {npmRoot = ./extensions;};
    npmConfigHook = pkgs.importNpmLock.npmConfigHook;
  };
in {
  imports = [
    ./theme.nix
    ./packages
  ];

  programs.pi-coding-agent = {
    enable = true;
    context = builtins.readFile ../common/context.md + "\n" + builtins.readFile ./context.md;
    settings = {
      tuiMode = "regular";
      defaultProvider = "openai";
      defaultModel = "gpt-6.2-sol";
      enabledModels = [
        "openai/gpt-6.2-astra"
        "openai/gpt-6.2-sol"
        "openai/gpt-6.1-terra"
        "openai/gpt-6-luna"
        "openrouter/~deepseek/deepseek-flash-latest"
      ];
      skills = [../common/skills];
      prompts = [./prompts];
      extensions = [customExtensions];
      enableInstallTelemetry = false;
    };
    models = lib.mkIf (openrouterKeyPath != null) {
      providers.openrouter.apiKey = "!cat ${openrouterKeyPath}";
    };
    keybindings = {
      "app.editor.external" = ["alt+e"];
    };
  };
  home.sessionVariables = {
    PI_SKIP_VERSION_CHECK = true;
    PI_TELEMETRY = false;
  };
}
