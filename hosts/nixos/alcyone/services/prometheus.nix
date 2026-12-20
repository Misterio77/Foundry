{
  config,
  outputs,
  lib,
  ...
}: let
  hosts = lib.attrNames outputs.nixosConfigurations;
in {
  services = {
    prometheus = {
      enable = true;
      # Client credentials are installed by sops-nix at runtime, outside the build sandbox.
      checkConfig = "syntax-only";
      globalConfig = {
        # Scrape a bit more frequently
        scrape_interval = "30s";
      };
      scrapeConfigs = map (job:
        job
        // lib.optionalAttrs ((job.scheme or "http") == "https") {
          tls_config = {
            cert_file = config.sops.secrets.prometheus-client-cert.path;
            key_file = config.sops.secrets.prometheus-client-key.path;
          };
        }) [
        {
          job_name = "authentik";
          scheme = "https";
          static_configs = [{targets = ["auth.m7.rs"];}];
        }
        {
          job_name = "authentik-worker";
          scheme = "https";
          metrics_path = "/metrics/worker";
          static_configs = [{targets = ["auth.m7.rs"];}];
        }
        {
          job_name = "nixbot";
          scheme = "https";
          static_configs = [{targets = ["ci.m7.rs"];}];
        }
        {
          job_name = "headscale";
          scheme = "https";
          static_configs = [{targets = ["tailscale.m7.rs"];}];
        }
        {
          job_name = "grafana";
          scheme = "https";
          static_configs = [{targets = ["dash.m7.rs"];}];
        }
        {
          job_name = "prometheus";
          scheme = "https";
          static_configs = [{targets = ["metrics.m7.rs"];}];
        }
        {
          job_name = "jellyfin";
          scheme = "https";
          static_configs = [{targets = ["media.m7.rs"];}];
        }
        {
          job_name = "nginx";
          scheme = "https";
          static_configs = [
            {
              targets = [
                "alcyone.m7.rs"
                "celaeno.m7.rs"
                "merope.m7.rs"
              ];
            }
          ];
        }
        {
          job_name = "feeder-monitor";
          static_configs = [
            {
              targets = ["merope:${toString outputs.nixosConfigurations.merope.config.services.feeder-monitor.port}"];
              labels.instance = "merope";
            }
          ];
        }
        {
          job_name = "hosts";
          scheme = "http";
          static_configs =
            map (hostname: {
              targets = [
                "${hostname}:${toString config.services.prometheus.exporters.node.port}"
                "${hostname}:${toString config.services.prometheus.exporters.nix-registry.port}"
              ];
              labels.instance = hostname;
            })
            hosts;
        }
      ];
      extraFlags = let
        prometheus = config.services.prometheus.package;
      in [
        # Custom consoles
        "--web.console.templates=${prometheus}/etc/prometheus/consoles"
        "--web.console.libraries=${prometheus}/etc/prometheus/console_libraries"
      ];
    };
    nginx.virtualHosts = {
      "metrics.m7.rs" = {
        forceSSL = true;
        enableACME = true;
        extraConfig = ''
          allow 127.0.0.1;
          allow ::1;
          allow ${outputs.nixosConfigurations.alcyone.config.services.headscale.settings.prefixes.v4};
          allow ${outputs.nixosConfigurations.alcyone.config.services.headscale.settings.prefixes.v6};
          deny all;
        '';
        locations = {
          "/".proxyPass = "http://localhost:${toString config.services.prometheus.port}";
          "= /metrics" = {
            proxyPass = "http://localhost:${toString config.services.prometheus.port}";
            extraConfig = ''
              if ($ssl_client_verify != SUCCESS) {
                return 403;
              }
            '';
          };
        };
      };
    };
  };

  sops.secrets = lib.genAttrs ["prometheus-client-cert" "prometheus-client-key"] (_: {
    sopsFile = ../secrets.yaml;
    owner = "prometheus";
    mode = "0400";
    restartUnits = ["prometheus.service"];
  });

  environment.persistence = {
    "/persist".directories = [
      {
        directory = "/var/lib/prometheus2";
        user = "prometheus";
        group = "prometheus";
        mode = "0700";
      }
    ];
  };
}
