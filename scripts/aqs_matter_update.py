"""Publish firmware images and install them on the sensors over Matter OTA.

The Matter server acts as the OTA provider. Images are uploaded to it and
matched to a sensor by vendor and product ID, so each variant only ever sees its
own images. The server has to run with --enable-test-net-dcl, since it does not
serve uploaded images otherwise. The image travels over Thread, which for a full
image takes several minutes.

The server answers an update request once the sensor has been offered the image,
not once it is installed, and an image that never gets back online is rolled
back by the sensor itself. So an update only counts once the sensor reports the
new version, and this waits for that.
"""

import argparse
import asyncio
import json
import os
import sys
import time

import aiohttp

MATTER_SERVER_URL = os.getenv("MATTER_SERVER_URL", "ws://localhost:5580/ws")

# Basic Information cluster (0x0028) attributes of the running firmware
SOFTWARE_VERSION_PATH = "0/40/9"
SOFTWARE_VERSION_STRING_PATH = "0/40/10"

# OTA Software Update Requestor cluster (0x002A) attributes
UPDATE_STATE_PATH = "0/42/2"
UPDATE_PROGRESS_PATH = "0/42/3"

UPDATE_STATE_NAMES = {
    1: "idle",
    2: "querying",
    3: "delayed on query",
    4: "downloading",
    5: "applying",
    6: "delayed on apply",
    7: "rolling back",
    8: "waiting for consent",
}

POLL_INTERVAL_S = 15


def parse_args():
    """Parse the subcommand and its arguments from the command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default=MATTER_SERVER_URL, help="Matter server WebSocket URL")

    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="Show the update offered to a node, if any")
    check.add_argument("node_id", type=int, help="Node id to check")
    check.set_defaults(version=None)

    publish = commands.add_parser("publish", help="Upload an OTA image to the Matter server")
    publish.add_argument("image", type=argparse.FileType("rb"), help="Matter .ota image, - for standard input")

    update = commands.add_parser("update", help="Install an update on a node and confirm it took")
    update.add_argument("node_id", type=int, help="Node id to update")
    update.add_argument(
        "version", nargs="?", type=int, help="Software version number to install, the offered one if omitted"
    )
    update.add_argument(
        "--wait-available",
        type=int,
        default=300,
        metavar="S",
        help="How long to wait for the node to be reachable before starting (default 300)",
    )
    update.add_argument(
        "--verify-timeout",
        type=int,
        default=1800,
        metavar="S",
        help="How long to wait for the node to report the new version; covers the "
        "transfer, the reboot and the 10 minute rollback window (default 1800)",
    )

    return parser.parse_args()


async def request(ws, command, args=None):
    """Send one command and return its result, raising on a server error."""
    await ws.send_json({"message_id": command, "command": command, "args": args or {}})
    while True:
        message = await ws.receive_json()
        if message.get("message_id") != command:
            continue
        if "error_code" in message:
            raise RuntimeError(f"{command} failed: {json.dumps(message)}")
        return message.get("result")


def running_version(node):
    """Return the (number, string) software version a node reports."""
    attributes = node.get("attributes", {})
    return attributes.get(SOFTWARE_VERSION_PATH), attributes.get(SOFTWARE_VERSION_STRING_PATH)


def update_status(node):
    """Describe how far a node reports to be with an update."""
    attributes = node.get("attributes", {})
    if not node.get("available"):
        return "unreachable"
    state = attributes.get(UPDATE_STATE_PATH)
    progress = attributes.get(UPDATE_PROGRESS_PATH)
    name = UPDATE_STATE_NAMES.get(state, "unknown")
    return name if progress is None else f"{name} {progress} %"


async def publish(session, ws, url, image):
    """Upload an OTA image to the Matter server and return the version it holds."""
    ticket = await request(ws, "initiate_ota_upload")
    upload_url = f"{url.removesuffix('/ws').replace('ws', 'http', 1)}/ota-upload/{ticket['upload_id']}"
    async with session.post(
        upload_url, data=image, headers={"Content-Type": "application/octet-stream"}
    ) as response:
        if response.status != 200:
            raise RuntimeError(f"Upload failed with HTTP {response.status}: {await response.text()}")
        return await response.json()


async def wait_available(ws, node_id, timeout_s):
    """Wait until the server can reach the node, returning its latest state.

    An update cannot be offered to a node the server cannot reach, which after a
    server restart takes a moment.
    """
    deadline = time.monotonic() + timeout_s
    while True:
        node = await request(ws, "get_node", {"node_id": node_id})
        if node.get("available"):
            return node
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Node {node_id} not reachable after {timeout_s} s.")
        print(f"Node {node_id} not reachable yet, waiting...")
        await asyncio.sleep(POLL_INTERVAL_S)


async def wait_for_version(ws, node_id, target, timeout_s):
    """Wait until the node reports the target version, returning whether it did."""
    deadline = time.monotonic() + timeout_s
    shown = None
    while time.monotonic() < deadline:
        node = await request(ws, "get_node", {"node_id": node_id})
        if node.get("available") and running_version(node)[0] == target:
            return True
        status = update_status(node)
        if status != shown:
            print(f"Node {node_id}: {status}")
            shown = status
        await asyncio.sleep(POLL_INTERVAL_S)
    return False


async def run(args):
    """Connect to the Matter server and carry out the requested subcommand.

    Returns the process exit code: 0 when published, up to date or updated, 1 otherwise.
    """
    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(args.url, heartbeat=30) as ws:
            await ws.receive_json()

            if args.command == "publish":
                stored = await publish(session, ws, args.url, args.image.read())
                print(
                    f"Published version {stored['software_version_string']} ({stored['software_version']}) "
                    f"for product ID {stored['pid']:#x}."
                )
                return 0

            if args.command == "update":
                node = await wait_available(ws, args.node_id, args.wait_available)
            else:
                node = await request(ws, "get_node", {"node_id": args.node_id})
            current, current_string = running_version(node)
            print(f"Node {args.node_id}: running version {current_string} ({current}).")

            if args.version is None:
                offered = await request(ws, "check_node_update", {"node_id": args.node_id})
                if offered is None or (current is not None and offered["software_version"] <= current):
                    print("Up to date.")
                    return 0
                print(
                    f"Version {offered['software_version_string']} ({offered['software_version']}) "
                    f"available from {offered['update_source']}."
                )
                if args.command == "check":
                    return 0
                target = offered["software_version"]
            else:
                # An explicit version the server does not hold for this node's
                # vendor and product ID fails in update_node, which is wanted: it
                # catches an image published for a different variant.
                target = args.version
                if current == target:
                    print("Already running that version.")
                    return 0

            await request(ws, "update_node", {"node_id": args.node_id, "software_version": target})

            print("Update offered, installing takes several minutes over Thread...")
            if await wait_for_version(ws, args.node_id, target, args.verify_timeout):
                print(f"Node {args.node_id} updated to {target}.")
                return 0

            node = await request(ws, "get_node", {"node_id": args.node_id})
            number, string = running_version(node)
            print(
                f"Node {args.node_id} still reports {string} ({number}) after {args.verify_timeout} s: "
                "the transfer was abandoned or the new image rolled back.",
                file=sys.stderr,
            )
            return 1


def main():
    """Run the requested subcommand, reporting any server error."""
    args = parse_args()
    try:
        return asyncio.run(run(args))
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
