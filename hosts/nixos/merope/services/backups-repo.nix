{
  services.borgbackup.repos.alcyone = {
    path = "/srv/backups/alcyone";
    authorizedKeys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHdnvXwdCRqbfVDUL/nil9+OBqK6OjBn1AP75DUvBFpW borg-alcyone@merope"
    ];
  };

  services.borgbackup.repos.taygeta = {
    path = "/srv/backups/taygeta";
    user = "borg-taygeta";
    group = "borg-taygeta";
    authorizedKeys = [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIBCJEuTc0dstL0dOk+fpZUj6oRe2mLE52OzXmzUWsDHu borg-taygeta@merope"
    ];
  };

  systemd.services.borgbackup-repo-alcyone.unitConfig.RequiresMountsFor = ["/srv/backups"];
  systemd.services.borgbackup-repo-taygeta.unitConfig.RequiresMountsFor = ["/srv/backups"];
}
