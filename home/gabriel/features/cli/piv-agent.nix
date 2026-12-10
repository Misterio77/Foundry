{
  config,
  pkgs,
  ...
}: let
  provider = "${pkgs.yubico-piv-tool}/lib/libykcs11.so";
in {
  services.ssh-agent = {
    enable = true;
    # ssh-agent matches the resolved, versioned library path.
    pkcs11Whitelist = ["${provider}.*"];
  };

  home.packages = [
    (pkgs.writeShellApplication {
      name = "ssh-piv-load";
      runtimeInputs = [pkgs.coreutils config.services.ssh-agent.package];
      text = ''
        if [[ -n ''${SSH_CONNECTION:-} || ''${SSH_AUTH_SOCK:-} != "$XDG_RUNTIME_DIR/${config.services.ssh-agent.socket}" ]]; then
          echo 'Run ssh-piv-load in a fresh local desktop shell.' >&2
          exit 1
        fi
        provider=$(realpath ${provider})
        # Replace just this provider after card swaps; preserve unrelated identities.
        SSH_ASKPASS_REQUIRE=never ssh-add -e "$provider" </dev/null >/dev/null 2>&1 || true
        exec ssh-add -s "$provider"
      '';
    })
  ];
}
