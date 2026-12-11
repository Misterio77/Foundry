{
  config,
  pkgs,
  ...
}: let
  jjw = pkgs.writeShellApplication {
    name = "jjw";
    runtimeInputs = [pkgs.jujutsu pkgs.util-linux];
    text = builtins.readFile ./jjw.sh;
  };
in {
  programs.jujutsu = {
    enable = true;
    settings = {
      user = {
        name = config.programs.git.settings.user.name;
        email = config.programs.git.settings.user.email;
      };
      ui = {
        pager = "less -FRX";
        show-cryptographic-signatures = true;
      };
      signing = {
        backend = "ssh";
        key = config.programs.git.signing.key;
        behavior = "drop";
        backends.ssh.allowed-signers = config.programs.git.settings.gpg.ssh.allowedSignersFile;
      };
      git.sign-on-push = true;
      revsets = {
        # Pick @ parents reachable from the nearest bookmarks.
        # Errors out if ambiguous, by design
        bookmark-advance-to = "@- & heads(::@ & bookmarks())::";
      };
      aliases = {
        tug = ["bookmark" "advance"];
      };
      template-aliases = {
        "gerrit_change_id(change_id)" = ''
          "Id0000000" ++ change_id.normal_hex()
        '';
      };
      templates = {
        draft_commit_description = ''
          concat(
            description,
            indent("JJ: ", concat(
              if(
                !description.contains("Change-Id: "),
                "Change-Id: " ++ gerrit_change_id(change_id) ++ "\n",
                "",
              ),
              "Change summary:\n",
              indent("     ", diff.summary()),
              "Full change:\n",
              "ignore-rest\n",
            )),
            diff.git(),
          )
        '';
      };
    };
  };

  xdg.configFile."fish/completions/jjw.fish".text = ''
    complete -c jjw -f
    complete -c jjw -n 'not __fish_seen_argument -s C -l create -s c -l command' -a '(jjw --list 2>/dev/null)'
  '';

  home.packages = [
    jjw
    pkgs.jj-hunk-tool
  ];
}
