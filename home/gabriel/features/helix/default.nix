{
  config,
  pkgs,
  lib,
  ...
}: let
  inherit (config) colorscheme;
  hash = builtins.hashString "md5" (builtins.toJSON colorscheme.colors);
in {
  home.sessionVariables.EDITOR = "hx";
  home.sessionVariables.COLORTERM = "truecolor";

  programs.helix = {
    enable = true;
    package = pkgs.helix;
    settings = {
      theme = "nix-${hash}";
      keys.normal.space.V = ":lsp-workspace-command todomd.changeView";
      editor = {
        soft-wrap.enable = true;
        lsp.display-inlay-hints = true;
        color-modes = true;
        line-number = "relative";
        bufferline = "multiple";
        indent-guides.render = true;
        file-picker.hidden = false;
        cursor-shape = {
          normal = "block";
          insert = "bar";
          select = "underline";
        };
      };
    };
    languages = {
      language = [
        {
          name = "nix";
          language-servers = ["nixd" "nil"];
          formatter.command = "alejandra";
        }
        {
          name = "todomd";
          scope = "text.todomd";
          language-id = "markdown";
          file-types = ["todomd" {glob = "**/session-*/tasks.md";}];
          roots = [".todomd-session"];
          language-servers = ["todomd"];
          indent = {
            tab-width = 2;
            unit = "  ";
          };
        }
        {
          name = "markdown";
          language-servers = ["marksman" "todomd"];
        }
      ];
      global-language-servers = ["colors"];
      language-server = {
        tinymist.config = {
          typstExtraArgs = ["main.typ"];
          exportPdf = "onType";
          outputPath = "$root/$name";
        };
        texlab.config.texlab = {
          build.onSave = true;
          latexFormatter = "latexindent";
        };

        scls.command = lib.getExe pkgs.simple-completion-language-server;
        todomd = {
          command = lib.getExe pkgs.todomd;
          args = ["lsp"];
        };
        colors.command = lib.getExe pkgs.uwu-colors;
      };
    };
    themes."nix-${hash}" = import ./theme.nix {inherit colorscheme;};
  };
  xdg.mimeApps = {
    associations.added."text/markdown" = ["Helix.desktop"];
    defaultApplications."text/markdown" = ["Helix.desktop"];
  };
  xdg.configFile."helix/runtime/grammars/todomd.so".source = "${pkgs.tree-sitter-todomd}/lib/todomd.so";
  xdg.configFile."helix/runtime/queries/todomd".source = "${pkgs.tree-sitter-todomd}/queries";
  xdg.configFile."helix/config.toml".onChange = ''
    ${pkgs.procps}/bin/pkill -u $USER -USR1 hx || true
  '';
}
