#
# TTTHERE — Start the Tracker/Backend server
#
# start_backend.py now starts the Tracker with all API routes
# instead of a bare backend.
#

"""
start_backend
~~~~~~~~~~~~~~~~~

This module provides the entry point for deploying the Tracker/Backend server.
The Tracker manages user authentication, peer registration, channels, and messages.
"""

import socket
import argparse

from apps.tracker import create_tracker

# Default port number
PORT = 8888

if __name__ == "__main__":
    """
    Entry point for launching the Tracker/Backend server.

    :arg --server-ip (str): IP address to bind the server (default: 0.0.0.0).
    :arg --server-port (int): Port number to bind the server (default: 9000).
    """

    parser = argparse.ArgumentParser(
        prog='Backend/Tracker',
        description='Start the Tracker/Backend process',
        epilog='Tracker daemon for AsynapRous chat application'
    )
    parser.add_argument('--server-ip',
        type=str,
        default='0.0.0.0',
        help='IP address to bind the server. Default is 0.0.0.0'
    )
    parser.add_argument(
        '--server-port',
        type=int,
        default=PORT,
        help='Port number to bind the server. Default is {}.'.format(PORT)
    )

    args = parser.parse_args()
    ip = args.server_ip
    port = args.server_port

    print("=" * 60)
    print("  AsynapRous Tracker/Backend Server")
    print("  Listening on {}:{}".format(ip, port))
    print("=" * 60)

    create_tracker(ip, port)

# KTTHERE
