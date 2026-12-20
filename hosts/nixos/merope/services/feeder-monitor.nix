{config, ...}: {
  sops.secrets.feeder-monitor = {
    sopsFile = ../secrets.yaml;
    restartUnits = ["feeder-monitor.service"];
  };

  services.feeder-monitor = {
    enable = true;
    address = "192.168.42.198";
    credentialsFile = config.sops.secrets.feeder-monitor.path;
    listenAddress = "0.0.0.0";
    meals = {
      "09:00" = 2;
      "12:00" = 2;
      "15:00" = 2;
      "18:00" = 2;
      "21:00" = 2;
    };
  };

  networking.firewall.interfaces.tailscale0.allowedTCPPorts = [config.services.feeder-monitor.port];
  environment.persistence."/persist".directories = [
    {
      directory = "/var/lib/feeder-monitor";
      user = "feeder-monitor";
      group = "feeder-monitor";
      mode = "0700";
    }
  ];
}
