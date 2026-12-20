{
  config,
  outputs,
  pkgs,
  ...
}: let
  inherit (outputs.nixosConfigurations.alcyone.config.services.headscale.settings) prefixes;
  inherit (config.services) nix-serve;
  tailnetOnly = ''
    allow 127.0.0.1;
    allow ::1;
    allow ${prefixes.v4};
    allow ${prefixes.v6};
    deny all;
  '';
in {
  sops.secrets.cache-sig-key = {
    sopsFile = ../secrets.yaml;
  };

  services = {
    nix-serve = {
      enable = true;
      bindAddress = "127.0.0.1";
      secretKeyFile = config.sops.secrets.cache-sig-key.path;
      package = pkgs.nix-serve;
    };
    nginx.virtualHosts."cache.m7.rs" = {
      forceSSL = true;
      enableACME = true;
      # Prefer cache.nixos.org (40). A return directive would bypass the access phase.
      locations."= /nix-cache-info" = {
        alias = pkgs.writeText "nix-cache-info" ''
          StoreDir: /nix/store
          WantMassQuery: 1
          Priority: 50
        '';
        extraConfig = tailnetOnly + "default_type text/plain;";
      };
      locations."/" = {
        proxyPass = "http://${nix-serve.bindAddress}:${toString nix-serve.port}";
        extraConfig = tailnetOnly;
      };
    };
  };
}
