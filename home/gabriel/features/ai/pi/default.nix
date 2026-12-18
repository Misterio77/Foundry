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
    postPatch = ''
      substituteInPlace read-audio.ts --replace-fail '"ffmpeg"' '"${lib.getExe pkgs.ffmpeg-headless}"'
    '';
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
      defaultProvider = "openai-codex";
      defaultModel = "gpt-6.2-sol";
      enabledModels = [
        "openai-codex/gpt-6.3-astra"
        "openai-codex/gpt-6.2-sol"
        "openai-codex/gpt-6.1-terra"
        "openai-codex/gpt-6-luna"
        "openrouter/~deepseek/deepseek-flash-latest"
      ];
      skills = [../common/skills];
      prompts = [./prompts];
      extensions = [customExtensions];
    };
    models = lib.mkIf (openrouterKeyPath != null) {
      providers.openrouter.apiKey = "!cat ${openrouterKeyPath}";
    };
    keybindings = {
      "app.editor.external" = ["alt+e"];
    };
  };
  home.sessionVariables.PI_SKIP_VERSION_CHECK = true;
}
