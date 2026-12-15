import base64
import hashlib
import json
import lzma
import re
import sys
import zlib
from pathlib import Path
from urllib.request import urlopen

config_url, client_url = sys.argv[1:]
source = Path("pkgs/runescape/source.json")
if not source.is_file():
    sys.exit("Run nix run .#runescape.updateScript from the Foundry root")

with urlopen(config_url, timeout=20) as response:
    lines = response.read().decode("latin-1").splitlines()
    fields = dict(line.split("=", 1) for line in lines if "=" in line)

crc = fields["download_crc_0"]
version = fields["server_version"]
if (
    fields["download_name_0"] != "rs2client.AppImage"
    or not re.fullmatch(r"-?[0-9]+", crc)
    or not version.isdecimal()
):
    sys.exit("Unexpected RuneScape client configuration")

with urlopen(client_url + crc, timeout=60) as response:
    image = lzma.decompress(response.read(), format=lzma.FORMAT_ALONE)
if zlib.crc32(image) != (int(crc) & 0xFFFFFFFF):
    sys.exit("Downloaded client does not match the advertised CRC")

pin = {
    "version": f"{version}.{int(crc) & 0xFFFFFFFF}",
    "crc": crc,
    "hash": "sha256-" + base64.b64encode(hashlib.sha256(image).digest()).decode(),
}
if pin == json.loads(source.read_text()):
    print(f"RuneScape {pin['version']} is current")
else:
    source.write_text(json.dumps(pin, indent=2) + "\n")
    print(f"Updated RuneScape to {pin['version']}")
