# Hardware unlock for bwctl

After `bwctl login`, run `bwctl hardware enroll --keys 2` in a terminal. Plug in only the requested key at each step. Registration and wrapping each need a touch; the FIDO2 PIN is the key's PIN, not the Bitwarden master password. Enrollment requires the master password and ends locked. Run `bwctl unlock`, `bwctl status`, and `bwctl lock` with each key before relying on it.

Once enrolled, terminal `bwctl unlock` uses the connected key. The desktop picker and `bwctl unlock --gui` offer **Use security key** first or **Use master password** without a key. Escape cancels instead of switching methods. `bwctl unlock --password` (optionally `--gui`) goes straight to the master-password prompt. `bwctl hardware forget` removes the SDK envelope and local records. To replace a lost key, enroll the full surviving/new set again. Keep offline recovery: hardware unlock doesn't authenticate a logged-out CLI profile, and deleting a local envelope doesn't erase backups of old vault data.

This uses new, non-discoverable FIDO2 credentials for `bwctl.invalid`, not Bitwarden's web passkeys or PIV. A verified WebAuthn assertion (signature, challenge, RP, presence and verification flags) supplies a PRF result. Each key independently wraps the same random 256-bit secret with AES-GCM. That secret, **not the YubiKey PIN**, protects the account-key envelope via Bitwarden's persistent SDK PIN-unlock mechanism. Neither the master password nor the raw account key is saved by `bwctl`. Losing only the local hardware record prevents hardware unlock; use the master password to re-enroll.

The agent creates a short-lived, one-use unlock request before prompting. Screen lock invalidates it. Removing a key after unlock does **not** lock the vault; the usual screen/idle lock still applies. As with the web vault, a compromised desktop can access secrets during use.

Only the inherited-socket worker gets the SDK enrollment/unlock routes. Ordinary `bw` is unchanged. The adapter is pinned to the tested CLI version; review it on upgrade. Upstream [desktop biometric unlock](https://github.com/bitwarden/clients/pull/22448) is a different provider, not direct FIDO2 unlock.
