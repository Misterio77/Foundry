{
  writeShellApplication,
  perl,
  wl-clipboard,
}:
writeShellApplication {
  name = "clip-unwrap";
  runtimeInputs = [perl wl-clipboard];
  text = builtins.readFile ./clip-unwrap.sh;
}
