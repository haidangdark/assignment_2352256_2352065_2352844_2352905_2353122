#
# TTTHERE — Tracker/Backend application for AsynapRous chat
#
# apps.tracker
# ~~~~~~~~~~~~~~~~~
#
# Central coordination server (Tracker) for the hybrid chat system.
# Provides user authentication, peer discovery, channel management,
# message storage, and friend system.
# All API endpoints use JSON for request/response bodies.
#

"""
apps.tracker
~~~~~~~~~~~~~~~~~

This module implements the Tracker application that acts as the central
coordination server. It provides:

  - User registration and authentication (RFC 7235 / RFC 6265)
  - Peer registration and discovery
  - Friend request/accept/reject system
  - Channel management (create, join, leave, kick)
  - Message storage and retrieval
  - Direct message history
"""

import json
import uuid
import time
import threading

from daemon import AsynapRous
from apps.database import (
    init_db, register_user, verify_user, user_exists,
    register_peer, unregister_peer, get_peer_list, get_peer_info,
    add_peer_to_list, update_peer_info,
    send_friend_request, accept_friend_request, reject_friend_request,
    get_friends, get_pending_friend_requests, are_friends,
    save_direct_message, get_direct_messages,
    create_channel, get_channels, join_channel, leave_channel,
    save_message, get_messages, get_channel_members_list,
    check_channel_access, kick_member,
)


app = AsynapRous()

# In-memory session store { session_token: username }
sessions = {}


# ============================================================
# Utility helpers
# ============================================================

def _get_session_user(headers):
    """Extract username from session cookie.

    :param headers (dict): HTTP headers dict (lowercase keys).
    :returns str or None: The authenticated username, or None.
    """
    auth_header = headers.get('authorization', '')
    if auth_header.lower().startswith('bearer '):
        token = auth_header.split(' ', 1)[1].strip()
        user = sessions.get(token)
        if user:
            return user

    cookie_str = headers.get('cookie', '')
    if cookie_str:
        for pair in cookie_str.split(';'):
            pair = pair.strip()
            if '=' in pair:
                k, v = pair.split('=', 1)
                if k.strip() == 'session_id':
                    token = v.strip()
                    return sessions.get(token)
    return None


def _json_response(data, status_code=200):
    """Build a JSON response body (bytes).

    :param data (dict): The response payload.
    :param status_code (int): HTTP status code (unused in body, for logging).
    :returns bytes: JSON-encoded response body.
    """
    return json.dumps(data).encode('utf-8')


def _parse_json_body(body):
    """Safely parse JSON from request body.

    :param body (str): Raw body string.
    :returns dict or None: Parsed JSON dict, or None on failure.
    """
    try:
        if isinstance(body, bytes):
            body = body.decode('utf-8')
        return json.loads(body) if body else {}
    except (json.JSONDecodeError, ValueError):
        return None


# ============================================================
# Auth Endpoints
# ============================================================

@app.route('/register', methods=['POST'])
def handle_register(headers, body):
    """Register a new user account.

    Expects JSON: {"username": "...", "password": "..."}
    Returns JSON with status and session_id on success.
    """
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    username = (data.get('username') or data.get('user') or '').strip()
    password = (data.get('password') or '').strip()

    if not username or not password:
        return _json_response(
            {"status": "error", "error": "Missing username or password"})

    if len(username) < 2:
        return _json_response(
            {"status": "error",
             "error": "Username must be at least 2 characters"})

    if len(password) < 3:
        return _json_response(
            {"status": "error",
             "error": "Password must be at least 3 characters"})

    success, msg = register_user(username, password)
    if success:
        print("=" * 50)
        print("  [Tracker] NEW USER REGISTERED: '{}'".format(username))
        print("=" * 50)
        return _json_response(
            {"status": "success", "message": msg})
    else:
        print("[Tracker] Registration failed for '{}': {}".format(
            username, msg))
        return _json_response(
            {"status": "error", "error": msg})


@app.route('/login', methods=['POST'])
def handle_login(headers, body):
    """Authenticate a user and issue a session token.

    Expects JSON: {"username": "...", "password": "..."}
    Returns JSON with session_id on success. The session_id is also
    set as a cookie by the response layer (auto-detect from JSON).
    """
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    username = (data.get('username') or data.get('user') or '').strip()
    password = (data.get('password') or '').strip()

    if not username or not password:
        return _json_response(
            {"status": "error", "error": "Missing credentials"})

    if verify_user(username, password):
        # Generate session token
        session_id = str(uuid.uuid4())
        sessions[session_id] = username

        print("=" * 50)
        print("  [Tracker] USER LOGGED IN: '{}'".format(username))
        print("  [Tracker] Session: {}".format(session_id[:16]))
        print("=" * 50)

        return _json_response({
            "status": "success",
            "session_id": session_id,
            "username": username,
            "message": "Login successful"
        })
    else:
        print("[Tracker] Login FAILED for '{}'".format(username))
        return _json_response(
            {"status": "error", "error": "Invalid username or password"})


@app.route('/logout', methods=['POST'], auth_required=True)
def handle_logout(headers, body):
    """Logout and invalidate session."""
    user = _get_session_user(headers)
    if user:
        # Remove session
        cookie_str = headers.get('cookie', '')
        for pair in cookie_str.split(';'):
            if '=' in pair:
                k, v = pair.split('=', 1)
                if k.strip() == 'session_id':
                    token = v.strip()
                    sessions.pop(token, None)
        unregister_peer(user)
        print("[Tracker] User '{}' LOGGED OUT".format(user))
    return _json_response(
        {"status": "success", "message": "Logged out"})


@app.route('/me', methods=['POST'], auth_required=True)
def handle_me(headers, body):
    """Return the current authenticated user's info."""
    user = _get_session_user(headers)
    if user:
        return _json_response(
            {"status": "success", "username": user})
    return _json_response(
        {"status": "error", "error": "Not authenticated"})


@app.route('/check-session', methods=['POST'])
def handle_check_session(headers, body):
    """Check if the current session is valid."""
    user = _get_session_user(headers)
    if user:
        return _json_response(
            {"status": "success", "username": user, "valid": True})
    return _json_response(
        {"status": "error", "valid": False})


# ============================================================
# Peer Management Endpoints
# ============================================================

@app.route('/submit-info', methods=['POST'], auth_required=True)
def handle_submit_info(headers, body):
    """Register peer info (IP:port) with the tracker.

    Expects JSON: {"ip": "...", "port": ..., "username": "..."}
    or {"ip_port": "host:port"}
    """
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    # Support both formats
    if 'port' in data:
        ip = data.get('ip', '127.0.0.1')
        port = int(data.get('port', 0))
    elif 'ip_port' in data:
        # Legacy single-string format: "ip:port"
        parts = data['ip_port'].split(':')
        ip = parts[0]
        port = int(parts[1]) if len(parts) > 1 else 0
    else:
        ip = '127.0.0.1'
        port = 0
        username = data.get('username', '')

    if not user:
        user = data.get('username', '')

    if not user:
        return _json_response(
            {"status": "error", "error": "Missing username"})

    # Check mapping limit: 1 user can only run 1 Terminal Port at a time
    current_peer_info = get_peer_info(user)
    if current_peer_info and current_peer_info['status'] == 'online':
        # If trying to use a DIFFERENT port while old one hasn't timed out (30s)
        if int(current_peer_info['port']) != int(port) and int(current_peer_info['port']) != 0:
            return _json_response(
                {"status": "error", "error": f"ERROR: Account '{user}' is already running a P2P Terminal on port {current_peer_info['port']}. Please close it first before using port {port}!"})

    register_peer(user, ip, port)
    print("[Tracker] Peer registered: '{}' at {}:{}".format(
        user, ip, port))
    return _json_response(
        {"status": "success", "message": "Peer info submitted"})


@app.route('/add-list', methods=['POST'], auth_required=True)
def handle_add_list(headers, body):
    """Add peer to the active peer list.

    Expects JSON: {"username": "...", "ip": "...", "port": ...}
    """
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    username = data.get('username', '')
    ip = data.get('ip', '127.0.0.1')
    port = int(data.get('port', 0))

    if not username:
        return _json_response(
            {"status": "error", "error": "Missing username"})

    add_peer_to_list(username, ip, port)
    print("[Tracker] Peer added to list: '{}' at {}:{}".format(
        username, ip, port))
    return _json_response(
        {"status": "success", "message": "Peer added to list"})


@app.route('/get-list', methods=['GET'])
@app.route('/get-list', methods=['POST'])
def handle_get_list(headers, body):
    """Get list of online peers."""
    peers = get_peer_list()
    return _json_response(
        {"status": "success", "peers": peers})


@app.route('/update-peer', methods=['PUT'], auth_required=True)
def handle_update_peer(headers, body):
    """Update peer connection info (PUT semantics = partial update)."""
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    username = data.get('username', '')
    ip = data.get('ip')
    port = data.get('port')

    if not username:
        return _json_response(
            {"status": "error", "error": "Missing username"})

    success, msg = update_peer_info(username, ip, port)
    return _json_response(
        {"status": "success" if success else "error", "message": msg})


# ============================================================
# P2P Messaging Endpoints
# ============================================================

@app.route('/connect-peer', methods=['POST'], auth_required=True)
def handle_connect_peer(headers, body):
    """Initialize P2P connection handshake (lookup peer info)."""
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    target = data.get('target_username', data.get('target', ''))
    if not target:
        return _json_response(
            {"status": "error", "error": "Missing target username"})

    peer = get_peer_info(target)
    if peer and peer['status'] == 'online':
        return _json_response({
            "status": "success",
            "ip": peer['ip'],
            "port": peer['port'],
            "message": "P2P Handshake Ready"
        })
    return _json_response(
        {"status": "error",
         "error": "Peer '{}' is offline or not found".format(target)})


@app.route('/send-peer', methods=['POST'], auth_required=True)
def handle_send_peer(headers, body):
    """Send a direct message to a peer via P2P.

    First saves to DB, then attempts P2P delivery via HTTP.
    Requires both users to be friends.
    """
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    target = data.get('target_username', data.get('target', ''))
    message = data.get('message', data.get('content', ''))

    if not target or not message:
        return _json_response(
            {"status": "error", "error": "Missing target or message"})

    if not user:
        user = data.get('sender', 'anonymous')

    # Check if users are friends
    if not are_friends(user, target):
        return _json_response(
            {"status": "error",
             "error": "You must be friends with '{}' to send "
                      "messages".format(target)})

    # Save message to DB
    save_direct_message(user, target, message)

    peer = get_peer_info(target)

    print("=" * 50)
    print("  [Tracker] DIRECT MESSAGE")
    print("  From: '{}' -> To: '{}'".format(user, target))
    print("  Content: {}".format(message[:100]))
    if peer and peer['status'] == 'online':
        print("  Peer: {}:{}".format(peer['ip'], peer['port']))
        
        delivered_directly = data.get('delivered_p2p_directly', False)
        if delivered_directly:
            print("  Delivery: P2P Success reported by Node (Skipping relay)")
        else:
            print("  Delivery: Attempting P2P HTTP relay (Fallback)...")
            # Attempt P2P delivery via HTTP in background thread
            _send_p2p_http_async(
                peer['ip'], peer['port'], user, target, message)
    else:
        print("  Delivery: STORED (peer offline)")
    print("=" * 50)

    return _json_response({
        "status": "success",
        "message": "Message sent",
        "peer_online": bool(peer and peer['status'] == 'online')
    })


@app.route('/broadcast-peer', methods=['POST'], auth_required=True)
def handle_broadcast(headers, body):
    """Broadcast a message to a channel via Tracker.

    This stores the message in the channel and also attempts
    P2P delivery to all online channel members.
    """
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    channel = data.get('channel', 'general')
    content = data.get('content', data.get('message', ''))
    sender = data.get('sender', user or 'anonymous')

    if not content:
        return _json_response(
            {"status": "error", "error": "Empty message"})

    # Save to channel
    save_message(channel, sender, content)

    print("=" * 50)
    print("  [Tracker] BROADCAST to #{}".format(channel))
    print("  From: '{}'".format(sender))
    print("  Content: {}".format(content[:100]))
    print("=" * 50)

    return _json_response(
        {"status": "success", "message": "Broadcast sent"})


@app.route('/p2p-receive', methods=['POST'])
def handle_p2p_receive(headers, body):
    """Receive a P2P message (from another peer via HTTP).

    Stores the message in direct_messages for message history.
    """
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    from_user = data.get('from', data.get('from_user', ''))
    to_user = data.get('to', data.get('to_user', ''))
    msg = data.get('msg', data.get('content', data.get('message', '')))

    if from_user and msg:
        if to_user and to_user != 'ALL':
            # Don't save duplicate — p2p-receive just stores locally
            save_direct_message(from_user, to_user, msg)
        print("[Tracker] P2P-RECEIVE: '{}' -> '{}': {}".format(
            from_user, to_user, msg[:100]))
        return _json_response({"status": "success"})

    return _json_response(
        {"status": "error", "error": "Invalid message format"})


@app.route('/get-msgs', methods=['POST'], auth_required=True)
def handle_get_msgs(headers, body):
    """Get direct message history between current user and target.

    Expects JSON: {"target_username": "..."}
    Returns message history from the database.
    """
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    target = data.get('target_username', data.get('target', ''))

    if target == 'ALL':
        # Get broadcast messages from 'general' channel
        msgs = get_messages('general', since=0, limit=200)
        formatted = [{"from": m['sender'], "to": "ALL",
                       "msg": m['content'],
                       "time": m['timestamp']} for m in msgs]
        return _json_response(
            {"status": "success", "messages": formatted})

    if not user:
        return _json_response(
            {"status": "error", "error": "Not authenticated"})

    messages = get_direct_messages(user, target, since=0, limit=200)
    formatted = [{"from": m['from'], "to": m['to'],
                   "msg": m['content'],
                   "time": m['timestamp']} for m in messages]
    return _json_response(
        {"status": "success", "messages": formatted})


# ============================================================
# Friend System Endpoints
# ============================================================

@app.route('/friends', methods=['POST'], auth_required=True)
def handle_friends(headers, body):
    """Get the current user's friend list, pending requests, and peer IPs."""
    user = _get_session_user(headers)
    if not user:
        return _json_response(
            {"status": "error", "error": "Not authenticated"})

    friends = get_friends(user)
    pending = get_pending_friend_requests(user)

    # Build peer IP mapping for friends
    peer_ips = {}
    for f in friends:
        peer = get_peer_info(f)
        if peer:
            peer_ips[f] = "{}:{}".format(peer['ip'], peer['port'])
        else:
            peer_ips[f] = ""

    my_info = get_peer_info(user)
    my_p2p_port = my_info['port'] if (my_info and my_info['status'] == 'online') else 0

    return _json_response({
        "status": "success",
        "friends": friends,
        "friend_requests": [p['from'] for p in pending],
        "peer_ips": peer_ips,
        "my_p2p_port": my_p2p_port
    })


@app.route('/add-friend', methods=['POST'], auth_required=True)
def handle_add_friend(headers, body):
    """Send a friend request to another user.

    Expects JSON: {"target_username": "..."}
    """
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    target = data.get('target_username', data.get('target', ''))
    if not target:
        return _json_response(
            {"status": "error",
             "error": "Missing target_username"})

    if not user:
        return _json_response(
            {"status": "error", "error": "Not authenticated"})

    success, msg = send_friend_request(user, target)

    if success:
        print("[Tracker] FRIEND REQUEST: '{}' -> '{}'".format(user, target))
    else:
        print("[Tracker] Friend request failed: {} -> {}: {}".format(
            user, target, msg))

    return _json_response({
        "status": "success" if success else "error",
        "message": msg
    })


@app.route('/accept-friend', methods=['POST'], auth_required=True)
def handle_accept_friend(headers, body):
    """Accept a pending friend request.

    Expects JSON: {"sender_username": "..."}
    The sender_username is the user who sent the original request.
    """
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    sender = data.get('sender_username', data.get('sender', ''))
    if not sender:
        return _json_response(
            {"status": "error", "error": "Missing sender_username"})

    if not user:
        return _json_response(
            {"status": "error", "error": "Not authenticated"})

    success, msg = accept_friend_request(sender, user)
    if success:
        print("=" * 50)
        print("  [Tracker] FRIENDSHIP ESTABLISHED!")
        print("  '{}' and '{}' are now friends".format(sender, user))
        print("=" * 50)

    return _json_response({
        "status": "success" if success else "error",
        "message": msg
    })


@app.route('/reject-friend', methods=['POST'], auth_required=True)
def handle_reject_friend(headers, body):
    """Reject a pending friend request."""
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    sender = data.get('sender_username', data.get('sender', ''))
    if not sender:
        return _json_response(
            {"status": "error", "error": "Missing sender_username"})

    success, msg = reject_friend_request(sender, user)
    return _json_response({
        "status": "success" if success else "error",
        "message": msg
    })


# ============================================================
# Channel Endpoints
# ============================================================

@app.route('/channels', methods=['GET'])
@app.route('/channels', methods=['POST'])
@app.route('/channels/list', methods=['POST'])
def handle_channels(headers, body):
    """Get available channels list."""
    channels = get_channels()
    return _json_response(
        {"status": "success",
         "channels": [c['name'] for c in channels]})


@app.route('/my-channels', methods=['POST'], auth_required=True)
def handle_my_channels(headers, body):
    """Get channels the current user is a member of."""
    user = _get_session_user(headers)
    if not user:
        return _json_response(
            {"status": "error", "error": "Not authenticated"})
    channels = get_channels(user)
    return _json_response(
        {"status": "success",
         "channels": channels})


@app.route('/create-channel', methods=['POST'], auth_required=True)
@app.route('/channels/create', methods=['POST'], auth_required=True)
def handle_create_channel(headers, body):
    """Create a new channel.

    Expects JSON: {"name": "...", "access_policy": "public/private"}
    """
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    name = data.get('name', '').strip()
    access_policy = data.get('access_policy', 'public')

    if not name:
        return _json_response(
            {"status": "error", "error": "Missing channel name"})

    success, msg = create_channel(name, access_policy, user or 'system')
    if success:
        print("[Tracker] Channel '{}' created by '{}'".format(name, user))

    return _json_response({
        "status": "success" if success else "error",
        "message": msg
    })


@app.route('/join-channel', methods=['POST'], auth_required=True)
def handle_join_channel(headers, body):
    """Join a channel."""
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    channel = data.get('channel', '').strip()
    if not channel:
        return _json_response(
            {"status": "error", "error": "Missing channel name"})

    success, msg = join_channel(channel, user or 'guest')
    return _json_response({
        "status": "success" if success else "error",
        "message": msg
    })


@app.route('/leave-channel', methods=['POST'], auth_required=True)
@app.route('/leave-channel', methods=['DELETE'], auth_required=True)
def handle_leave_channel(headers, body):
    """Leave a channel (supports both POST and DELETE)."""
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    channel = data.get('channel', '').strip()
    if not channel:
        return _json_response(
            {"status": "error", "error": "Missing channel name"})

    success, msg = leave_channel(channel, user or 'guest')
    return _json_response({
        "status": "success" if success else "error",
        "message": msg
    })


@app.route('/channel-members', methods=['POST'], auth_required=True)
def handle_channel_members(headers, body):
    """Get members of a channel."""
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    channel = data.get('channel', '').strip()
    if not channel:
        return _json_response(
            {"status": "error", "error": "Missing channel name"})

    members = get_channel_members_list(channel)
    return _json_response(
        {"status": "success", "members": members})


@app.route('/kick-member', methods=['DELETE'], auth_required=True)
def handle_kick_member(headers, body):
    """Kick a member from a channel. Only channel owner can kick."""
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    channel = data.get('channel', '')
    target = data.get('target', '')

    if not channel or not target:
        return _json_response(
            {"status": "error",
             "error": "Missing channel or target"})

    success, msg = kick_member(channel, target, user or 'guest')
    if success:
        print("[Tracker] '{}' KICKED from #{} by '{}'".format(
            target, channel, user))
    return _json_response({
        "status": "success" if success else "error",
        "message": msg
    })


@app.route('/get-messages', methods=['POST'], auth_required=True)
@app.route('/channels/messages', methods=['POST'], auth_required=True)
def handle_get_messages(headers, body):
    """Get messages from a channel.

    Expects JSON: {"channel": "...", "since": 0, "name": "..."}
    Supports both 'channel' and 'name' keys for compatibility.
    """
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    channel = data.get('channel', data.get('name', 'general'))
    since = float(data.get('since', 0))

    msgs = get_messages(channel, since)
    formatted = [{"sender": m['sender'], "content": m['content'],
                   "timestamp": m['timestamp'],
                   # Compatibility fields
                   "from": m['sender'], "msg": m['content'],
                   "time": m['timestamp']} for m in msgs]
    return _json_response(
        {"status": "success", "messages": formatted})


@app.route('/channels/send', methods=['POST'], auth_required=True)
def handle_channels_send(headers, body):
    """Send a message to a channel (alternative endpoint)."""
    user = _get_session_user(headers)
    data = _parse_json_body(body)
    if not data:
        return _json_response(
            {"status": "error", "error": "Invalid JSON"})

    name = data.get('name', '')
    msg = data.get('message', '')

    if not name or not msg:
        return _json_response(
            {"status": "error", "error": "Missing name or message"})

    sender = user or 'anonymous'
    save_message(name, sender, msg)

    print("[Tracker] CHANNEL MSG #{}: '{}' says: {}".format(
        name, sender, msg[:100]))

    return _json_response(
        {"status": "success", "message": "Channel message sent"})


# ============================================================
# Heartbeat
# ============================================================

@app.route('/heartbeat', methods=['POST'])
def handle_heartbeat(headers, body):
    """Heartbeat endpoint for peers to keep alive status."""
    data = _parse_json_body(body)
    if not data:
        return _json_response({"status": "success"})

    username = data.get('username', '')
    if username:
        peer = get_peer_info(username)
        if peer:
            register_peer(username, peer['ip'], peer['port'])
    return _json_response({"status": "success"})


# ============================================================
# P2P HTTP delivery helper
# ============================================================

def _send_p2p_http_async(peer_ip, peer_port, from_user, to_user, message):
    """Send a P2P message via HTTP in a background thread.

    :param peer_ip (str): Target peer's IP address.
    :param peer_port (int): Target peer's port.
    :param from_user (str): Sender username.
    :param to_user (str): Receiver username.
    :param message (str): Message content.
    """
    import urllib.request
    import urllib.error

    def _deliver():
        try:
            url = "http://{}:{}/p2p-receive".format(peer_ip, peer_port)
            msg_obj = {
                "from": from_user,
                "to": to_user,
                "msg": message,
                "time": time.time()
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(msg_obj).encode('utf-8'),
                headers={'Content-Type': 'application/json'}
            )
            urllib.request.urlopen(req, timeout=5)
            print("[Tracker] P2P delivery to {}:{} SUCCEEDED".format(
                peer_ip, peer_port))
        except Exception as e:
            print("[Tracker] P2P delivery to {}:{} FAILED: {}".format(
                peer_ip, peer_port, e))

    t = threading.Thread(target=_deliver, daemon=True)
    t.start()


# ============================================================
# Tracker entry point
# ============================================================

def create_tracker(ip, port):
    """Initialize and start the Tracker application.

    :param ip (str): IP address to bind to.
    :param port (int): Port number to listen on.
    """
    init_db()

    print("=" * 60)
    print("  AsynChat Tracker Server")
    print("  Listening on {}:{}".format(ip, port))
    print("=" * 60)
    print("[Tracker] Endpoints:")
    print("  POST /register   — Register new user")
    print("  POST /login      — Login + get session_id")
    print("  POST /logout     — Logout")
    print("  POST /me         — Get current user info")
    print("  POST /submit-info — Register peer IP:port")
    print("  GET  /get-list   — List online peers")
    print("  POST /friends    — Get friend list")
    print("  POST /add-friend — Send friend request")
    print("  POST /accept-friend — Accept friend request")
    print("  POST /send-peer  — Send P2P message")
    print("  POST /broadcast-peer — Broadcast to channel")
    print("  POST /get-msgs   — Get DM history")
    print("  POST /get-messages — Get channel messages")
    print("=" * 60)

    app.prepare_address(ip, port)
    app.run()

# KTTHERE
