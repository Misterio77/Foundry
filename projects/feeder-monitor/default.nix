{
  lib,
  python3Packages,
}:
python3Packages.buildPythonApplication {
  pname = "feeder-monitor";
  version = "0.1.0";
  pyproject = true;
  src = lib.cleanSource ./.;

  build-system = [python3Packages.setuptools];
  dependencies = with python3Packages; [
    prometheus-client
    tinytuya
  ];
  nativeCheckInputs = [python3Packages.pytestCheckHook];

  meta = {
    description = "Local Tuya feeder event monitor and Prometheus exporter";
    mainProgram = "feeder-monitor";
    platforms = lib.platforms.linux;
  };
}
