{
  runCommand,
  bitwarden-cli,
  nodejs_22,
  makeWrapper,
}:
# Patch only the agent worker. Keep the pinned upstream JS/WASM and ordinary bw intact.
assert bitwarden-cli.version == "2026.10.1";
  runCommand "bwctl-private-worker-${bitwarden-cli.version}" {nativeBuildInputs = [makeWrapper];} ''
    upstream=${bitwarden-cli}/lib/node_modules/@bitwarden/clients
    mkdir -p "$out/lib/build" "$out/bin"
    ln -s "$upstream/node_modules" "$out/lib/"
    for entry in "$upstream"/build/*; do
      ln -s "$entry" "$out/lib/build/"
    done
    rm "$out/lib/build/bw.js"
    ln -s ${./worker.cjs} "$out/lib/worker.cjs"
    awk '
      {
        # Repeating auto-unlock rewrites the vault twice per command. Check the live key like bw serve.
        guard += gsub(/hasUserKey = yield this\.serviceContainer\.unlockService\.unlockWithAutoUnlockKey\(userId\);/,
                      "hasUserKey = yield this.serviceContainer.keyService.hasUserKey(userId);")
        dispatch += gsub(/yield external_commander_namespaceObject\.program\.parseAsync\(process\.argv\);/,
                         "yield require(\"../worker.cjs\")(external_commander_namespaceObject.program, CliUtils, serveConfigurator, external_rxjs_namespaceObject.firstValueFrom);")
        print
      }
      END {if (guard != 1 || dispatch != 1) exit 1}
    ' "$upstream/build/bw.js" > "$out/lib/build/bw.js"
    makeWrapper ${nodejs_22}/bin/node "$out/bin/bwctl-private-worker" --add-flags "$out/lib/build/bw.js"
  ''
