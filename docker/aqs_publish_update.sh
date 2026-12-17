#!/usr/bin/env bash
#
# Publish a firmware update to the Matter server and install it on the given
# sensor nodes, one at a time.
#
# SOURCE is the image path without its extension, local or scp style. The .ota
# image is checked against the .json manifest next to it and uploaded to the
# Matter server through the client container, so the server can run on any host.
# With DOCKER_HOST set to ssh://user@host, it runs on the build machine against
# the bridge on that host.
# Each node is then updated in turn, and the next one is only started once the
# previous one reports the new version, so a bad image stops at the first board.

set -euo pipefail

CLIENT_CONTAINER="aqs_matter_client"
SOAK_MINUTES=0

usage() {
    cat <<USAGE
Usage: ${0##*/} [options] SOURCE [NODE ...]

SOURCE   image without extension, e.g.
           ../firmware-esp32c6/bin/aqs_001/aqs_001-1.2.1
           paavo@192.168.0.224:Projects/air-quality-sensor/firmware-esp32c6/bin/aqs_001/aqs_001-1.2.1
         The .ota and .json next to it are both needed.
NODE     Matter node ids to update, in order. With none, the image is only
         published: the server offers it to a sensor once an update of that
         sensor is requested, so sensors do not install one on their own.

Options:
  -s MINUTES  wait this long between nodes, to watch one before the next
  -h          this help

Environment:
  DOCKER_HOST  ssh://user@host of the bridge, to run from the build machine

Examples:
  DOCKER_HOST=ssh://paavop@192.168.0.74 ${0##*/} ../firmware-esp32c6/bin/aqs_001/aqs_001-1.2.1 10 12
  ${0##*/} -s 30 ./aqs_001-1.2.1 10 12
USAGE
}

die() { echo "error: $*" >&2; exit 1; }

while getopts ":s:h" opt; do
    case "$opt" in
        s) SOAK_MINUTES="$OPTARG" ;;
        h) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
shift $((OPTIND - 1))

[[ $# -ge 1 ]] || { usage >&2; exit 2; }
[[ $SOAK_MINUTES =~ ^[0-9]+$ ]] || die "-s takes whole minutes"
SOURCE="${1%.ota}"
SOURCE="${SOURCE%.json}"
shift
NODES=("$@")

STAGING="$(mktemp -d)"
trap 'rm -rf -- "$STAGING"' EXIT

IMAGE_NAME="$(basename "${SOURCE#*:}")"
echo "=== Fetching $IMAGE_NAME ==="
if [[ $SOURCE == *:* && $SOURCE != /* && $SOURCE != ./* ]]; then
    scp "$SOURCE.ota" "$SOURCE.json" "$STAGING/"
else
    cp "$SOURCE.ota" "$SOURCE.json" "$STAGING/"
fi

# Check the manifest describes this very image before it is uploaded: the right
# file name, and a checksum that survived the copy.
MANIFEST_INFO="$(python3 - "$STAGING/$IMAGE_NAME.json" "$STAGING/$IMAGE_NAME.ota" <<'PY'
import base64, hashlib, json, sys
manifest = json.load(open(sys.argv[1]))["modelVersion"]
image = open(sys.argv[2], "rb").read()
name = sys.argv[2].rsplit("/", 1)[-1]
if manifest["otaUrl"] != f"file:///{name}":
    sys.exit(f"manifest otaUrl {manifest['otaUrl']} does not name {name}")
if base64.b64encode(hashlib.sha256(image).digest()).decode() != manifest["otaChecksum"]:
    sys.exit("image checksum does not match the manifest")
print(manifest["softwareVersion"], manifest["softwareVersionString"], hex(manifest["pid"]))
PY
)"
read -r VERSION VERSION_STRING PRODUCT_ID <<<"$MANIFEST_INFO"
echo "Version $VERSION_STRING ($VERSION) for product ID $PRODUCT_ID."

echo "=== Publishing ==="
docker exec -i "$CLIENT_CONTAINER" python -u aqs_matter_update.py publish - < "$STAGING/$IMAGE_NAME.ota"

if [[ ${#NODES[@]} -eq 0 ]]; then
    echo "No nodes given, published only. Run again with node ids to install it."
    exit 0
fi

for i in "${!NODES[@]}"; do
    node="${NODES[$i]}"
    if [[ $i -gt 0 && $SOAK_MINUTES -gt 0 ]]; then
        echo "=== Waiting $SOAK_MINUTES min before the next node ==="
        sleep $((SOAK_MINUTES * 60))
    fi
    echo "=== Updating node $node ==="
    if ! docker exec "$CLIENT_CONTAINER" python -u aqs_matter_update.py update "$node" "$VERSION"; then
        die "node $node did not end up on $VERSION_STRING, not updating the remaining nodes"
    fi
done

echo "=== All nodes on $VERSION_STRING ==="
