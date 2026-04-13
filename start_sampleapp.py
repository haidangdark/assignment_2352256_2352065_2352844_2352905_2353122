#
# TTTHERE — Start the WebApp server
#
# start_sampleapp.py now starts the Chat WebApp (serves UI + forwards API to tracker)
#

"""
start_sampleapp
~~~~~~~~~~~~~~~~~

This module provides the entry point for the Chat WebApp.
It serves the chat UI (HTML/CSS/JS) and forwards API requests to the Tracker.
"""

import json
import socket
import argparse

from apps.chatapp import create_chatapp

PORT = 8000  # Default port for WebApp

if __name__ == "__main__":
    # Parse command-line arguments to configure server IP and port
    parser = argparse.ArgumentParser(
        prog='WebApp',
        description='Start the Chat WebApp process',
        epilog='WebApp daemon for AsynapRous chat application'
    )
    parser.add_argument('--server-ip', default='0.0.0.0')
    parser.add_argument('--server-port', type=int, default=PORT)

    args = parser.parse_args()
    ip = args.server_ip
    port = args.server_port

    print("=" * 60)
    print("  AsynapRous Chat WebApp")
    print("  Listening on {}:{}".format(ip, port))
    print("  Open http://localhost:{} in your browser".format(port))
    print("=" * 60)

    create_chatapp(ip, port)

# KTTHERE
# python start_peer.py --username alice --port 6001 --password 123
# python start_peer.py --username bob --port 6002 --password 123
# python start_peer.py --username dang --port 6003 --password 123 
# python start_peer.py --username nhat --port 6004 --password 123
# python start_peer.py --username hai --port 6005 --password 123 
# python start_backend.py
# python start_sampleapp.py --server-port 8000
