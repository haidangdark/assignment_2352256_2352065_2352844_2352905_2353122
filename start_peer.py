#
# TTTHERE — Start a Peer process
#
# start_peer.py
# ~~~~~~~~~~~~~~~~~
#
# Entry point for launching a peer node.
# Each peer runs:
#   - P2P TCP server on --port (e.g., 6001)
#   - HTTP server for browser on --port + 1000 (e.g., 7001)
#
# Usage:
#   python start_peer.py --port 6001
#   python start_peer.py --port 6002
#
# Users register and login through the web UI at http://localhost:<port+1000>
#

import argparse
from apps.peer import create_peer

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        prog='Peer',
        description='Start a peer process for P2P chat',
        epilog='Peer daemon for AsynChat application'
    )
    parser.add_argument('--ip', type=str, default='127.0.0.1',
                        help='IP address to bind (default: 127.0.0.1)')
    parser.add_argument('--port', type=int, required=True,
                        help='P2P TCP port (HTTP UI will be port+1000)')
    parser.add_argument('--tracker-host', type=str, default='127.0.0.1',
                        help='Tracker server IP (default: 127.0.0.1)')
    parser.add_argument('--tracker-port', type=int, default=8888,
                        help='Tracker server port (default: 8888)')

    args = parser.parse_args()

    print("=" * 60)
    print("  AsynChat Peer Node")
    print("  P2P TCP:  {}:{}".format(args.ip, args.port))
    print("  HTTP UI:  http://{}:{}".format(args.ip, args.port + 1000))
    print("  Tracker:  {}:{}".format(args.tracker_host, args.tracker_port))
    print("  Status:   Waiting for user to register/login via Web UI...")
    print("=" * 60)

    create_peer(
        ip=args.ip,
        port=args.port,
        tracker_host=args.tracker_host,
        tracker_port=args.tracker_port,
    )

# KTTHERE

# python start_backend.py
# python start_sampleapp.py --server-port 8000
# python start_peer.py --port 6001
# python start_peer.py --port 6002
# python start_peer.py --port 6003
# python start_peer.py --port 6004
# python start_peer.py --port 6005

