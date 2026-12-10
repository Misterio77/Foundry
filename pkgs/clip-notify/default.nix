{
  lib,
  writeShellApplication,
  gawk,
  coreutils,
  libnotify,
  wl-clipboard,
}:
(writeShellApplication {
  name = "clip-notify";
  runtimeInputs = [gawk coreutils libnotify wl-clipboard];
  text = builtins.readFile ./clip-notify.sh;
  meta = with lib; {
    licenses = licenses.mit;
    platforms = platforms.all;
    mainProgram = "clip-notify";
  };
})
