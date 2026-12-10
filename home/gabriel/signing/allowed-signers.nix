{writeText}:
writeText "gabriel-git-allowed-signers" (
  builtins.concatStringsSep "" (map (key: ''hi@m7.rs namespaces="git" ${builtins.readFile key}'') [./daily.pub ./spare.pub])
)
