#
# TTTHERE — ChatApp WebApp (Standalone mode / without peer.py)
#
# apps.chatapp
# ~~~~~~~~~~~~~~~~~
#
# Serves the chat UI and acts as a RESTful proxy to the Tracker.
# This module provides a standalone WebApp mode that can also act
# as a combined Tracker+Peer when no tracker_url is specified.
#

"""
apps.chatapp
~~~~~~~~~~~~~~~~~

This module implements the Chat WebApp that serves the browser-based
chat UI (HTML/CSS/JS) and forwards API requests to the Tracker server.
"""

import json
import uuid
import time
import socket
import threading

from daemon import AsynapRous

app = AsynapRous()

# Tracker URL (None = this instance IS the tracker)
TRACKER_URL = None
TRACKER_HOST = '127.0.0.1'
TRACKER_PORT = 8888


def _forward_to_tracker(method, path, body, headers=None):
    """Forward a request to the Tracker server.

    :param method (str): HTTP method.
    :param path (str): URL path on tracker.
    :param body: Request body (dict or str).
    :param headers (dict): Original request headers for cookie forwarding.
    :returns bytes: JSON response bytes.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(5.0)
    try:
        s.connect((TRACKER_HOST, TRACKER_PORT))

        if isinstance(body, dict):
            body_str = json.dumps(body)
        elif body is None:
            body_str = ""
        else:
            body_str = str(body)

        body_bytes = body_str.encode('utf-8')

        request = "{} {} HTTP/1.1\r\n".format(method, path)
        request += "Host: {}:{}\r\n".format(TRACKER_HOST, TRACKER_PORT)
        request += "Content-Type: application/json\r\n"
        request += "Content-Length: {}\r\n".format(len(body_bytes))

        # Forward cookies & Auth from original request
        if headers:
            if headers.get('cookie'):
                request += "Cookie: {}\r\n".format(headers['cookie'])
            if headers.get('authorization'):
                request += "Authorization: {}\r\n".format(headers['authorization'])

        request += "Connection: close\r\n"
        request += "\r\n"

        s.sendall(request.encode('utf-8') + body_bytes)

        response = b""
        while True:
            try:
                chunk = s.recv(4096)
                if not chunk:
                    break
                response += chunk
            except socket.timeout:
                break

        s.close()

        # Extract JSON body from HTTP response
        if b'\r\n\r\n' in response:
            resp_body = response.split(b'\r\n\r\n', 1)[1]
            # Try to parse and re-encode to ensure valid JSON
            try:
                data = json.loads(resp_body.decode('utf-8'))
                return json.dumps(data).encode('utf-8')
            except (json.JSONDecodeError, UnicodeDecodeError):
                return resp_body

        return json.dumps(
            {"status": "error", "error": "Empty response from tracker"}
        ).encode('utf-8')

    except (socket.error, ConnectionRefusedError) as e:
        return json.dumps(
            {"status": "error",
             "error": "Tracker unreachable: {}".format(e)}
        ).encode('utf-8')
    finally:
        try:
            s.close()
        except Exception:
            pass


def _parse_json_body(body):
    """Parse JSON body safely."""
    try:
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        return json.loads(body) if body else {}
    except (json.JSONDecodeError, ValueError):
        return None


# ============================================================
# Auth routes — forwarded to Tracker
# ============================================================

@app.route('/register', methods=['POST'])
def handle_register(headers, body):
    """Forward registration to Tracker."""
    return _forward_to_tracker('POST', '/register', body, headers)


@app.route('/login', methods=['POST'])
def handle_login(headers, body):
    """Forward login to Tracker."""
    return _forward_to_tracker('POST', '/login', body, headers)


@app.route('/logout', methods=['POST'], auth_required=True)
def handle_logout(headers, body):
    """Forward logout to Tracker."""
    return _forward_to_tracker('POST', '/logout', body, headers)


@app.route('/me', methods=['POST'], auth_required=True)
def handle_me(headers, body):
    """Forward /me to Tracker."""
    return _forward_to_tracker('POST', '/me', body or '{}', headers)


@app.route('/check-session', methods=['POST'])
def handle_check_session(headers, body):
    """Forward session check to Tracker."""
    return _forward_to_tracker(
        'POST', '/check-session', body or '{}', headers)


# ============================================================
# Peer management — forwarded to Tracker
# ============================================================

@app.route('/submit-info', methods=['POST'], auth_required=True)
def handle_submit_info(headers, body):
    return _forward_to_tracker('POST', '/submit-info', body, headers)


@app.route('/add-list', methods=['POST'], auth_required=True)
def handle_add_list(headers, body):
    return _forward_to_tracker('POST', '/add-list', body, headers)


@app.route('/get-list', methods=['GET'])
@app.route('/get-list', methods=['POST'])
def handle_get_list(headers, body):
    return _forward_to_tracker('POST', '/get-list', body or '{}', headers)


@app.route('/update-peer', methods=['PUT'], auth_required=True)
def handle_update_peer(headers, body):
    return _forward_to_tracker('PUT', '/update-peer', body, headers)


# ============================================================
# Friend system — forwarded to Tracker
# ============================================================

@app.route('/friends', methods=['POST'], auth_required=True)
def handle_friends(headers, body):
    return _forward_to_tracker('POST', '/friends', body or '{}', headers)


@app.route('/add-friend', methods=['POST'], auth_required=True)
def handle_add_friend(headers, body):
    return _forward_to_tracker('POST', '/add-friend', body, headers)


@app.route('/accept-friend', methods=['POST'], auth_required=True)
def handle_accept_friend(headers, body):
    return _forward_to_tracker(
        'POST', '/accept-friend', body, headers)


@app.route('/reject-friend', methods=['POST'], auth_required=True)
def handle_reject_friend(headers, body):
    return _forward_to_tracker(
        'POST', '/reject-friend', body, headers)


# ============================================================
# P2P Messaging — forwarded to Tracker
# ============================================================

@app.route('/connect-peer', methods=['POST'], auth_required=True)
def handle_connect_peer(headers, body):
    return _forward_to_tracker(
        'POST', '/connect-peer', body, headers)


@app.route('/send-peer', methods=['POST'], auth_required=True)
def handle_send_peer(headers, body):
    return _forward_to_tracker('POST', '/send-peer', body, headers)


@app.route('/broadcast-peer', methods=['POST'], auth_required=True)
@app.route('/broadcast', methods=['POST'], auth_required=True)
def handle_broadcast(headers, body):
    return _forward_to_tracker(
        'POST', '/broadcast-peer', body, headers)


@app.route('/p2p-receive', methods=['POST'])
def handle_p2p_receive(headers, body):
    """Receive P2P message via HTTP (can be called by peer directly)."""
    return _forward_to_tracker(
        'POST', '/p2p-receive', body, headers)


@app.route('/get-msgs', methods=['POST'], auth_required=True)
def handle_get_msgs(headers, body):
    return _forward_to_tracker('POST', '/get-msgs', body, headers)


# ============================================================
# Channel routes — forwarded to Tracker
# ============================================================

@app.route('/channels', methods=['GET'])
@app.route('/channels', methods=['POST'])
@app.route('/channels/list', methods=['POST'])
def handle_channels(headers, body):
    return _forward_to_tracker(
        'POST', '/channels/list', body or '{}', headers)


@app.route('/create-channel', methods=['POST'], auth_required=True)
@app.route('/channels/create', methods=['POST'], auth_required=True)
def handle_create_channel(headers, body):
    return _forward_to_tracker(
        'POST', '/channels/create', body, headers)


@app.route('/join-channel', methods=['POST'], auth_required=True)
def handle_join_channel(headers, body):
    return _forward_to_tracker(
        'POST', '/join-channel', body, headers)


@app.route('/leave-channel', methods=['POST'], auth_required=True)
@app.route('/leave-channel', methods=['DELETE'], auth_required=True)
def handle_leave_channel(headers, body):
    return _forward_to_tracker(
        'POST', '/leave-channel', body, headers)


@app.route('/channel-members', methods=['POST'], auth_required=True)
def handle_channel_members(headers, body):
    return _forward_to_tracker(
        'POST', '/channel-members', body, headers)


@app.route('/kick-member', methods=['DELETE'], auth_required=True)
def handle_kick_member(headers, body):
    return _forward_to_tracker(
        'POST', '/kick-member', body, headers)


@app.route('/get-messages', methods=['POST'], auth_required=True)
@app.route('/channels/messages', methods=['POST'], auth_required=True)
def handle_get_messages(headers, body):
    return _forward_to_tracker(
        'POST', '/get-messages', body, headers)


@app.route('/channels/send', methods=['POST'], auth_required=True)
def handle_channels_send(headers, body):
    return _forward_to_tracker(
        'POST', '/channels/send', body, headers)


@app.route('/heartbeat', methods=['POST'])
def handle_heartbeat(headers, body):
    return _forward_to_tracker(
        'POST', '/heartbeat', body or '{}', headers)


# ============================================================
# Entry point
# ============================================================

def create_chatapp(ip, port, tracker_url=None):
    """Initialize and start the Chat WebApp.

    :param ip (str): IP address to bind.
    :param port (int): Port to listen on.
    :param tracker_url (str): Tracker URL (e.g. 'http://localhost:9000').
                              None = connect to default tracker.
    """
    global TRACKER_HOST, TRACKER_PORT, TRACKER_URL

    if tracker_url:
        TRACKER_URL = tracker_url
        # Parse host:port from URL
        url = tracker_url.replace('http://', '').replace('https://', '')
        parts = url.split(':')
        TRACKER_HOST = parts[0]
        TRACKER_PORT = int(parts[1]) if len(parts) > 1 else 9000

    print("=" * 60)
    print("  AsynapRous Chat WebApp")
    print("  Listening on {}:{}".format(ip, port))
    print("  Tracker: {}:{}".format(TRACKER_HOST, TRACKER_PORT))
    print("  Open http://localhost:{} in your browser".format(port))
    print("=" * 60)

    app.prepare_address(ip, port)
    app.run()

# KTTHERE
