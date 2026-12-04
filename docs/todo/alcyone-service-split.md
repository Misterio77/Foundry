# Alcyone service split

Losing Taygeta should cost application availability, not mail delivery, new
mail logins, VPN coordination, authoritative Git or monitoring history. Move
applications one at a time. Keep Headscale and Gablogin: this is a change of
host, not of network, identity provider or access policy.

## Placement and access

| Host | Keep or move here |
| --- | --- |
| Alcyone | Mail/autoconfiguration, Authentik, Headscale/DERP, authoritative Git, static sites/shortlinks/redirects, files and Prometheus |
| Taygeta | Screenshare and native x86 builds; move Grafana, Firefly, FreshRSS, avatars and Radicale here |
| Celaeno | Nixbot, binary cache and native ARM builds |
| Merope | Media, photos, residential downloads, bulk storage and backup repositories |

Alcyone has reliable outbound SMTP, and Dovecot needs Gablogin for new logins.
Keep those together. A guest should still be able to open Grafana and sign in
without joining the tailnet. Firefly also keeps its current split: Gablogin for
the public browser UI, Firefly credentials for the public API. Sharing an app
host with Grafana is an accepted risk for the ledger. FreshRSS, Radicale and
the files service stay tailnet-only; photos and album sharing are out of scope.

Preserve service names, TLS and existing accounts. Point moved applications at
Taygeta rather than relaying their traffic through Alcyone. Grant only the
cross-host access each app needs; being a tailnet member is not authorization.

## Prepare Taygeta

- [ ] Park GTNH, its management socket and Dynmap, and Factorio. Remove game
  listeners and firewall allowances, not the worlds, saves or database. Keep
  the on-disk owners and persistence paths so the games can be resumed.
- [ ] Budget builds and application memory on the four-vCPU, 16 GB host. Check
  interactive latency during a native x86 build before adding more services.
- [ ] Establish persistence, consistent backups and a restore check for each
  incoming stateful service. [Backup coverage](../backups.md) on Alcyone does
  not follow a directory to Taygeta automatically.
- [ ] Provision only each moved app's secrets for Taygeta, not access to
  Alcyone's entire secret file. Keep backup retention/deletion authority
  outside the app host.

## Move one service at a time

| Order | Service | Acceptance before removing the old instance |
| --- | --- | --- |
| 1 | Grafana | A guest can sign in off-tailnet at the same URL and see the intended dashboards, not admin controls. Keep dashboards and datasource provisioning; allow only the required Prometheus query interface from Taygeta, not admin or remote-write access. |
| 2 | Firefly | Existing logins open the same ledgers. Check the native API client, mail and the PTAX job; run the job on one host only. |
| 3 | FreshRSS | Subscriptions, read state and API access survive; exactly one feed updater runs and access still requires the tailnet. |
| 4 | Avatars | Move the generator/cache and remove the localhost name override. Gablogin still works when the avatar origin is unavailable. |
| 5 | Radicale | Existing principals see the same collections, shares and URLs; test browser login and a DAV client read/write. Keep the directory credential scoped. |

For each move:

1. Prepare the destination without admitting writes or starting duplicate jobs.
   Replace localhost-only dependencies with narrowly scoped connections. In
   particular, Firefly and Radicale need their [outpost integration](../authentik.md),
   not an unrestricted route to Authentik's private endpoints.
2. Quiesce the source, take a consistent checkpoint, and move the database and
   files together. Switch ingress and writers only for that service.
3. Check the client workflows above, backups and [scrape mTLS](../metrics-mtls.md).
   Keep the former source read-only until acceptance. If Taygeta has accepted
   writes, reconcile them before switching back; changing DNS cannot undo them.
4. Remove the old vhost, credentials, jobs, database roles and unused runtimes
   after acceptance. Retire old persistence and backup coverage only once
   replacement coverage is verified; deleting historical data is a separate decision.

## What the split does not isolate

Keep Prometheus on Alcyone. Bound scrape time, response sizes, samples and
labels; budget storage so monitoring cannot starve mail. Keep exporter client
certificate checks and alert on missing targets, storage pressure and failed
upgrades. A compromised exporter can still lie about its own metrics. Future
remote logs should use per-host ingestion identities without deletion rights.

Keep the existing [host-side upgrade checks](../../modules/nixos/nixbot-auto-upgrade.nix)
using pinned signing keys, HTTPS branch membership and the timestamp gate,
plus the [CI signature check](../../hosts/nixos/celaeno/services/nixbot.nix).
Periodic upgrades do not need a new approval step or local evaluation on Alcyone.
The builders and cache remain trusted for artifact contents: a signed source
revision does not prove the binaries were built faithfully. The split removes
direct access to Alcyone's data, not that supply-chain dependency.
