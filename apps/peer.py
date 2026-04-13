#
# TTTHERE — Peer Node for AsynapRous hybrid chat
#
# apps.peer
# ~~~~~~~~~~~~~~~~~
#
# Peer node that runs both a P2P TCP server for direct messaging
# and an HTTP mini-server to serve the browser-based chat UI.
# Communicates with the Tracker for user auth, peer discovery,
# and friend management.
#

"""
apps.peer
~~~~~~~~~~~~~~~~~

This module implements the Peer Node for the hybrid chat system.
Each peer runs:
  1. A P2P TCP server for direct message exchange (custom PEER/1.0 protocol)
  2. An HTTP mini-server to serve the chat UI to the browser
  3. Periodic heartbeat + refresh tasks

The peer registers with the Tracker on startup and periodically
refreshes its peer list and friend information.
"""

import asyncio
import json
import time
import socket
import threading
import inspect

from daemon import AsynapRous
from daemon.httpadapter import HttpAdapter
from daemon.request import Request
from daemon.response import Response

def _parse_json_body(body):
    """Parse JSON body bytes or string."""
    if not body:
        return {}
    if isinstance(body, bytes):
        try:
            body = body.decode('utf-8')
        except UnicodeDecodeError:
            pass
    if isinstance(body, str):
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {}
    if isinstance(body, dict):
        return body
    return {}

class PeerNode:
    """Peer node for hybrid P2P chat.

    Node starts without a user. Users register/login via the Web UI.
    Once logged in, the node binds to that user for P2P operations.

    :param ip (str): IP address to bind the P2P server.
    :param p2p_port (int): Port for P2P TCP server.
    :param tracker_host (str): Tracker's IP address.
    :param tracker_port (int): Tracker's port number.
    """

    def __init__(self, ip, p2p_port, tracker_host, tracker_port):
        self.username = None  # Set when user logs in via Web UI
        self.ip = ip
        self.p2p_port = p2p_port
        self.http_port = p2p_port + 1000  # HTTP UI port
        self.tracker_host = tracker_host
        self.tracker_port = tracker_port

        # State
        self.session_id = None
        self.valid_tokens = set()  # Tokens validated on this node
        self.connected_peers = {}  # {username: {ip, port, status}}
        self.friends = []          # [username, ...]
        self.friend_requests = []  # [username, ...]
        self.messages = []         # Local message store
        self.running = True

        # HTTP app for serving chat UI and API
        self.http_app = AsynapRous()

        self._setup_http_routes()

    # ============================================================
    # HTTP request to Tracker (blocking, run in executor)
    # ============================================================

    def _http_request(self, method, path, body=None,
                      client_cookie=None, client_auth=None):
        """Send a synchronous HTTP request to the Tracker.

        :param method (str): HTTP method (GET/POST).
        :param path (str): URL path.
        :param body (dict or str): Request body.
        :param client_cookie (str): The originating client's cookie
            string to forward (RFC 6265 access control).
        :param client_auth (str): The originating client's Authorization
            header to forward (used to avoid cross-port cookie collisions).
        :returns dict: Parsed JSON response or error dict.
        """
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(5.0)
        try:
            s.connect((self.tracker_host, self.tracker_port))

            if isinstance(body, dict):
                body_str = json.dumps(body)
            elif body is None:
                body_str = ""
            else:
                body_str = str(body)

            body_bytes = body_str.encode('utf-8')

            request = "{} {} HTTP/1.1\r\n".format(method, path)
            request += "Host: {}:{}\r\n".format(
                self.tracker_host, self.tracker_port)
            request += "Content-Type: application/json\r\n"
            request += "Content-Length: {}\r\n".format(len(body_bytes))

            # Forward the CLIENT's real cookie for proper access
            # control (not the node's cached session_id).
            cookie_val = client_cookie or (
                "session_id={}".format(self.session_id)
                if self.session_id else "")
            if cookie_val:
                request += "Cookie: {}\r\n".format(cookie_val)
            if client_auth:
                request += "Authorization: {}\r\n".format(client_auth)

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

            # Parse JSON from response body
            if b'\r\n\r\n' in response:
                resp_body = response.split(b'\r\n\r\n', 1)[1]
                try:
                    return json.loads(resp_body.decode('utf-8'))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    return {"status": "error",
                            "error": "Invalid response from tracker"}
            return {"status": "error", "error": "Empty response"}

        except (socket.error, ConnectionRefusedError) as e:
            return {"status": "error",
                    "error": "Tracker unreachable: {}".format(e)}
        finally:
            try:
                s.close()
            except Exception:
                pass

    async def _async_http_request(self, method, path, body=None,
                                  client_cookie=None, client_auth=None):
        """Non-blocking wrapper around _http_request.

        Uses run_in_executor to avoid blocking the asyncio event loop.

        :param method (str): HTTP method.
        :param path (str): URL path.
        :param body (dict or str): Request body.
        :param client_cookie (str): Client's cookie string to forward.
        :param client_auth (str): Client's Authorization header to forward.
        :returns dict: Parsed JSON response.
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, self._http_request, method, path, body,
            client_cookie, client_auth)

    def _local_cookie_name(self):
        """Return the browser cookie name dedicated to this peer HTTP port."""
        return "peer_session_{}".format(self.http_port)

    def _extract_client_cookie(self, headers):
        """Extract a tracker-compatible session cookie from request headers.

        Uses the per-peer cookie first, then falls back to the legacy
        ``session_id`` cookie. The returned value is normalized to the
        tracker's expected cookie name.

        :param headers (dict): Request headers (lowercase keys).
        :returns str or None: Cookie string in the form ``session_id=...``.
        """
        cookie_str = headers.get('cookie', '') if headers else ''
        if not cookie_str:
            return None

        cookies = {}
        for pair in cookie_str.split(';'):
            pair = pair.strip()
            if '=' not in pair:
                continue
            key, value = pair.split('=', 1)
            cookies[key.strip()] = value.strip()

        for key in (self._local_cookie_name(), 'session_id'):
            if cookies.get(key):
                return "session_id={}".format(cookies[key])
        return None

    def _extract_client_auth(self, headers):
        """Extract the raw Authorization header from the client's request."""
        if not headers:
            return None
        auth_header = headers.get('authorization', '')
        return auth_header or None

    def _validate_local_session(self, headers):
        """Validate that the client's session token matches this node.

        :param headers (dict): Request headers (lowercase keys).
        :returns bool: True if valid session.
        """
        # Check Bearer token
        auth_header = headers.get('authorization', '') if headers else ''
        if auth_header.lower().startswith('bearer '):
            token = auth_header.split(' ', 1)[1].strip()
            if token in self.valid_tokens:
                return True

        # Check Cookie
        cookie_str = headers.get('cookie', '') if headers else ''
        accepted_cookie_names = {self._local_cookie_name(), 'session_id'}
        if cookie_str:
            for pair in cookie_str.split(';'):
                pair = pair.strip()
                if '=' in pair:
                    k, v = pair.split('=', 1)
                    if k.strip() in accepted_cookie_names:
                        token = v.strip()
                        if token in self.valid_tokens:
                            return True
        return False

    def _build_local_auth_response(self, payload, token=None, clear_cookie=False):
        """Build a JSON HTTP response with this peer's dedicated auth cookie."""
        resp = Response()
        extra_headers = None
        cookie_name = self._local_cookie_name()
        if token is not None:
            extra_headers = {
                "Set-Cookie": "{}={}; Path=/; HttpOnly".format(
                    cookie_name, token)
            }
        elif clear_cookie:
            extra_headers = {
                "Set-Cookie": "{}=; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
                              "Path=/; HttpOnly".format(cookie_name)
            }
        json_bytes = json.dumps(payload).encode('utf-8')
        return resp.build_json_api_response(
            json_bytes, extra_headers=extra_headers)

    # ============================================================
    # Peer registration and auto-login
    # ============================================================

    def _submit_peer_info(self):
        """Submit peer info to tracker after login."""
        if not self.username or not self.session_id:
            return
        submit_result = self._http_request("POST", "/submit-info", {
            "username": self.username,
            "ip": self.ip,
            "port": self.p2p_port,
            "ip_port": "{}:{}".format(self.ip, self.http_port)
        })
        print("[Node:{}] Submitted peer info: {}:{}".format(
            self.p2p_port, self.ip, self.p2p_port))

    # ============================================================
    # P2P TCP Protocol (PEER/1.0)
    # ============================================================

    def build_peer_message(self, msg_type, to_user, channel, body_str):
        """Build a PEER/1.0 protocol message.

        :param msg_type (str): MESSAGE, BROADCAST, PING, PONG.
        :param to_user (str): Target username or '*'.
        :param channel (str): Channel name.
        :param body_str (str): Message body.
        :returns bytes: Complete PEER/1.0 message.
        """
        body_bytes = body_str.encode('utf-8')
        msg = "PEER/1.0\r\n"
        msg += "Type: {}\r\n".format(msg_type)
        msg += "From: {}\r\n".format(self.username)
        msg += "To: {}\r\n".format(to_user)
        msg += "Channel: {}\r\n".format(channel)
        msg += "Timestamp: {}\r\n".format(int(time.time()))
        msg += "Length: {}\r\n".format(len(body_bytes))
        msg += "\r\n"
        return msg.encode('utf-8') + body_bytes

    async def handle_incoming_peer(self, reader, writer):
        """Handle incoming P2P TCP connections (PEER/1.0 protocol).

        :param reader (StreamReader): Async stream reader.
        :param writer (StreamWriter): Async stream writer.
        """
        addr = writer.get_extra_info('peername')
        try:
            data = await asyncio.wait_for(reader.read(8192), timeout=10.0)
            if not data:
                writer.close()
                return

            msg = data.decode('utf-8', errors='ignore')

            if msg.startswith('PEER/1.0'):
                # Parse PEER/1.0 protocol
                header_part, body = msg.split('\r\n\r\n', 1) \
                    if '\r\n\r\n' in msg else (msg, '')
                headers = {}
                for line in header_part.split('\r\n')[1:]:
                    if ': ' in line:
                        k, v = line.split(': ', 1)
                        headers[k] = v

                msg_type = headers.get('Type', 'MESSAGE')
                from_user = headers.get('From', 'unknown')
                to_user = headers.get('To', self.username)
                channel = headers.get('Channel', 'p2p')

                if msg_type == 'PING':
                    # Respond with PONG
                    pong = self.build_peer_message(
                        'PONG', from_user, channel, 'pong')
                    writer.write(pong)
                    await writer.drain()
                elif msg_type == 'MESSAGE':
                    print("=" * 50)
                    print("  [Peer {}] RECEIVED P2P MESSAGE".format(
                        self.username))
                    print("  From: '{}'  (via TCP)".format(from_user))
                    print("  Content: {}".format(body[:200]))
                    print("=" * 50)

                    # Store message locally
                    self.messages.append({
                        "from": from_user,
                        "to": to_user,
                        "msg": body,
                        "time": time.time(),
                        "via": "P2P-TCP"
                    })
                elif msg_type == 'BROADCAST':
                    print("[Peer {}] BROADCAST from '{}': {}".format(
                        self.username, from_user, body[:200]))
                    self.messages.append({
                        "from": from_user,
                        "to": "ALL",
                        "msg": body,
                        "time": time.time(),
                        "via": "P2P-TCP"
                    })
            else:
                print("[Peer {}] Unknown protocol from {}".format(
                    self.username, addr))
        except asyncio.TimeoutError:
            pass
        except Exception as e:
            print("[Peer {}] P2P handler error: {}".format(
                self.username, e))
        finally:
            writer.close()

    async def send_to_peer(self, target_user, message):
        """Send a direct message to another peer via P2P TCP.

        Falls back to HTTP if TCP fails.

        :param target_user (str): Target peer's username.
        :param message (str): Message content.
        :returns bool: True if delivery succeeded.
        """
        peer = self.connected_peers.get(target_user)
        if not peer:
            # Try to get peer info from tracker
            result = await self._async_http_request(
                "POST", "/connect-peer",
                {"target_username": target_user})
            if result.get('status') == 'success':
                peer = {"ip": result['ip'], "port": result['port']}
                self.connected_peers[target_user] = peer
            else:
                print("[Peer {}] Cannot find peer '{}': {}".format(
                    self.username, target_user,
                    result.get('error', 'Unknown')))
                return False

        # Try P2P TCP first
        print("=" * 50)
        print("  [Peer {}] SENDING P2P MESSAGE".format(self.username))
        print("  To: '{}' at {}:{}".format(
            target_user, peer['ip'], peer['port']))
        print("  Content: {}".format(message[:200]))
        print("=" * 50)

        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(peer['ip'], int(peer['port'])),
                timeout=5.0)
            msg_bytes = self.build_peer_message(
                'MESSAGE', target_user, 'p2p', message)
            writer.write(msg_bytes)
            await writer.drain()
            writer.close()
            print("[Peer {}] ✓ P2P TCP delivery to '{}' SUCCEEDED".format(
                self.username, target_user))
            return True
        except Exception as e:
            print("[Peer {}] P2P TCP to '{}' failed: {}".format(
                self.username, target_user, e))
            print("[Peer {}] Falling back to HTTP P2P...".format(
                self.username))

            # Fallback: send via HTTP to peer's HTTP server
            try:
                http_port = int(peer['port']) + 1000
                result = await self._async_http_request_to_peer(
                    peer['ip'], http_port, "/p2p-receive", {
                        "from": self.username,
                        "to": target_user,
                        "msg": message,
                        "time": time.time()
                    })
                if result.get('status') == 'success':
                    print("[Peer {}] ✓ HTTP P2P delivery to '{}' "
                          "SUCCEEDED".format(self.username, target_user))
                    return True
            except Exception as e2:
                print("[Peer {}] HTTP P2P also failed: {}".format(
                    self.username, e2))

            return False

    async def _async_http_request_to_peer(self, host, port, path, body):
        """Send an HTTP request to another peer's HTTP server.

        :param host (str): Peer's IP.
        :param port (int): Peer's HTTP port.
        :param path (str): URL path.
        :param body (dict): Request body.
        :returns dict: Parsed JSON response.
        """
        def _send():
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(5.0)
            try:
                s.connect((host, port))
                body_str = json.dumps(body)
                body_bytes = body_str.encode('utf-8')

                request = "POST {} HTTP/1.1\r\n".format(path)
                request += "Host: {}:{}\r\n".format(host, port)
                request += "Content-Type: application/json\r\n"
                request += "Content-Length: {}\r\n".format(len(body_bytes))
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
                if b'\r\n\r\n' in response:
                    resp_body = response.split(b'\r\n\r\n', 1)[1]
                    return json.loads(resp_body.decode('utf-8'))
                return {"status": "error"}
            except Exception as e:
                return {"status": "error", "error": str(e)}
            finally:
                try:
                    s.close()
                except Exception:
                    pass

        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _send)

    # ============================================================
    # Periodic tasks (non-blocking via run_in_executor)
    # ============================================================

    async def refresh_peers(self):
        """Periodically refresh peer list and friend info from Tracker."""
        while self.running:
            # Only refresh if a user is logged in
            if not self.username or not self.session_id:
                await asyncio.sleep(5)
                continue

            try:
                # Heartbeat
                await self._async_http_request(
                    "POST", "/heartbeat",
                    {"username": self.username})

                # Re-submit info to keep alive
                await self._async_http_request(
                    "POST", "/submit-info", {
                        "username": self.username,
                        "ip": self.ip,
                        "port": self.p2p_port,
                        "ip_port": "{}:{}".format(
                            self.ip, self.http_port)
                    })

                # Get peer list
                result = await self._async_http_request(
                    "POST", "/get-list", {})
                if result.get('status') == 'success':
                    for p in result.get('peers', []):
                        if p['username'] != self.username:
                            self.connected_peers[p['username']] = {
                                "ip": p['ip'],
                                "port": p['port'],
                                "status": p['status']
                            }

                # Get friends list
                friends_result = await self._async_http_request(
                    "POST", "/friends", {})
                if friends_result.get('status') == 'success':
                    self.friends = friends_result.get('friends', [])
                    self.friend_requests = friends_result.get(
                        'friend_requests', [])

            except Exception as e:
                print("[Node:{}] Refresh error: {}".format(
                    self.p2p_port, e))

            await asyncio.sleep(10)

    # ============================================================
    # HTTP Routes for chat UI
    # ============================================================

    def _setup_http_routes(self):
        """Register HTTP routes for the peer's web UI."""
        peer_self = self

        # --- Server-side auth for chat page (RFC 7235) ---

        @self.http_app.route('/chat.html', methods=['GET'])
        async def http_chat_page(headers, body):
            """Serve chat.html only to authenticated users.

            If the client has no valid session, redirect to login.
            This prevents unauthenticated access at the server level.
            """
            if not peer_self._validate_local_session(headers):
                from daemon.response import Response
                resp = Response()
                return resp.build_redirect('/login.html')
            return None

        # --- Forward auth routes to tracker ---

        @self.http_app.route('/register', methods=['POST'])
        async def http_register(headers, body):
            result = await peer_self._async_forward_to_tracker(
                'POST', '/register', body, headers)
            try:
                data = _parse_json_body(body)
                res_data = json.loads(result.decode('utf-8') if isinstance(result, bytes) else result)
                reg_user = data.get('username', '?')
                if res_data.get('status') == 'success':
                    print("=" * 50)
                    print("  [Node:{}] NEW USER '{}' REGISTERED via this node".format(
                        peer_self.p2p_port, reg_user))
                    print("=" * 50)
            except Exception:
                pass
            return result

        @self.http_app.route('/login', methods=['POST'])
        async def http_login(headers, body):
            data = _parse_json_body(body)
            login_username = data.get('username', '') if data else ''

            result = await peer_self._async_forward_to_tracker(
                'POST', '/login', body, headers)

            try:
                res_data = json.loads(
                    result.decode('utf-8')
                    if isinstance(result, bytes) else result)
            except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
                return result

            if res_data.get('status') == 'success':
                old_user = peer_self.username
                peer_self.username = res_data.get('username', login_username)
                peer_self.session_id = res_data.get('session_id', '')
                # Track valid token for local auth checks
                peer_self.valid_tokens.add(peer_self.session_id)
                peer_self.messages = []
                peer_self.connected_peers = {}
                peer_self.friends = []
                peer_self.friend_requests = []
                if old_user and old_user != peer_self.username:
                    print("=" * 50)
                    print("  [Node:{}] Released previous user '{}'".format(
                        peer_self.p2p_port, old_user))
                    print("=" * 50)
                print("=" * 50)
                print("  [Node:{}] USER '{}' LOGGED IN".format(
                    peer_self.p2p_port, peer_self.username))
                print("  Session: {}...".format(peer_self.session_id[:16]))
                print("=" * 50)
                await asyncio.to_thread(peer_self._submit_peer_info)
                return peer_self._build_local_auth_response(
                    res_data, token=peer_self.session_id)

            return result

        @self.http_app.route('/logout', methods=['POST'],
                             auth_required=True)
        async def http_logout(headers, body):
            old_user = peer_self.username
            result = await peer_self._async_forward_to_tracker(
                'POST', '/logout', body, headers)
            logout_payload = None
            try:
                logout_payload = json.loads(
                    result.decode('utf-8')
                    if isinstance(result, bytes) else result)
            except Exception:
                logout_payload = None
            if peer_self.session_id:
                peer_self.valid_tokens.discard(peer_self.session_id)
            peer_self.username = None
            peer_self.session_id = None
            peer_self.messages = []
            peer_self.connected_peers = {}
            peer_self.friends = []
            peer_self.friend_requests = []
            print("=" * 50)
            print("  [Node:{}] USER '{}' LOGGED OUT — Node is now free".format(
                peer_self.p2p_port, old_user))
            print("=" * 50)
            if isinstance(logout_payload, dict):
                return peer_self._build_local_auth_response(
                    logout_payload, clear_cookie=True)
            return result

        @self.http_app.route('/me', methods=['POST'],
                             auth_required=True)
        async def http_me(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/me', body, headers)

        @self.http_app.route('/check-session', methods=['POST'])
        async def http_check_session(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/check-session', body, headers)

        # --- Forward peer management to tracker ---

        @self.http_app.route('/submit-info', methods=['POST'],
                             auth_required=True)
        async def http_submit_info(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/submit-info', body, headers)

        @self.http_app.route('/get-list', methods=['GET'])
        @self.http_app.route('/get-list', methods=['POST'])
        async def http_get_list(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/get-list', body or '{}', headers)

        # --- Forward friend routes to tracker ---

        @self.http_app.route('/friends', methods=['POST'],
                             auth_required=True)
        async def http_friends(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/friends', body or '{}', headers)

        @self.http_app.route('/add-friend', methods=['POST'],
                             auth_required=True)
        async def http_add_friend(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/add-friend', body, headers)

        @self.http_app.route('/accept-friend', methods=['POST'],
                             auth_required=True)
        async def http_accept_friend(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/accept-friend', body, headers)

        @self.http_app.route('/reject-friend', methods=['POST'],
                             auth_required=True)
        async def http_reject_friend(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/reject-friend', body, headers)

        # --- Forward channel routes to tracker ---

        @self.http_app.route('/channels', methods=['GET'])
        @self.http_app.route('/channels', methods=['POST'])
        @self.http_app.route('/channels/list', methods=['POST'])
        async def http_channels(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/channels/list', body or '{}', headers)

        @self.http_app.route('/create-channel', methods=['POST'],
                             auth_required=True)
        @self.http_app.route('/channels/create', methods=['POST'],
                             auth_required=True)
        async def http_create_channel(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/channels/create', body, headers)

        @self.http_app.route('/join-channel', methods=['POST'],
                             auth_required=True)
        async def http_join_channel(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/join-channel', body, headers)

        @self.http_app.route('/leave-channel', methods=['POST'],
                             auth_required=True)
        @self.http_app.route('/leave-channel', methods=['DELETE'],
                             auth_required=True)
        async def http_leave_channel(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/leave-channel', body, headers)

        @self.http_app.route('/channel-members', methods=['POST'],
                             auth_required=True)
        async def http_channel_members(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/channel-members', body, headers)

        @self.http_app.route('/kick-member', methods=['DELETE'],
                             auth_required=True)
        async def http_kick_member(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/kick-member', body, headers)

        # --- Message routes ---

        @self.http_app.route('/get-messages', methods=['POST'],
                             auth_required=True)
        @self.http_app.route('/channels/messages', methods=['POST'],
                             auth_required=True)
        async def http_get_messages(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/get-messages', body, headers)

        @self.http_app.route('/channels/send', methods=['POST'],
                             auth_required=True)
        async def http_channels_send(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/channels/send', body, headers)

        @self.http_app.route('/get-msgs', methods=['POST'],
                             auth_required=True)
        async def http_get_msgs(headers, body):
            result = await peer_self._async_forward_to_tracker(
                'POST', '/get-msgs', body, headers)
            # Inject P2P/Tracker connection state metadata
            try:
                res_data = json.loads(result.decode('utf-8'))
                if res_data.get('status') == 'success' and 'messages' in res_data:
                    for msg in res_data['messages']:
                        via = "Tracker"
                        msg_text = msg.get('msg', msg.get('content', ''))
                        msg_sender = msg.get('sender', msg.get('from', ''))

                        for local_msg in reversed(peer_self.messages):
                            if (local_msg['msg'] == msg_text
                                    and local_msg['from'] == msg_sender):
                                via = local_msg.get('via', 'P2P')
                                break

                        msg['via'] = via
                return json.dumps(res_data).encode('utf-8')
            except Exception:
                return result

        @self.http_app.route('/broadcast-peer', methods=['POST'],
                             auth_required=True)
        @self.http_app.route('/broadcast', methods=['POST'],
                             auth_required=True)
        async def http_broadcast(headers, body):
            # Forward to tracker for storage
            result = await peer_self._async_forward_to_tracker(
                'POST', '/broadcast-peer', body, headers)
            try:
                data = json.loads(body if isinstance(body, str)
                                  else body.decode('utf-8'))
                sender = data.get('sender', peer_self.username)
                content = data.get('content',
                                   data.get('message', ''))
                channel = data.get('channel', 'general')
                print("=" * 50)
                print("  [Peer {}] BROADCAST to #{}".format(
                    peer_self.username, channel))
                print("  Content: {}".format(content[:100]))
                print("=" * 50)

                # Also send P2P BROADCAST frames directly to
                # all known online peers (true peer broadcast).
                for peer_name, peer_info in (
                        peer_self.connected_peers.items()):
                    if peer_name != sender:
                        try:
                            reader, writer = await asyncio.wait_for(
                                asyncio.open_connection(
                                    peer_info['ip'],
                                    int(peer_info['port'])),
                                timeout=3.0)
                            msg_bytes = peer_self.build_peer_message(
                                'BROADCAST', peer_name, channel,
                                content)
                            writer.write(msg_bytes)
                            await writer.drain()
                            writer.close()
                        except Exception as e:
                            print("[Peer {}] P2P broadcast to "
                                  "'{}' failed: {}".format(
                                      peer_self.username,
                                      peer_name, e))
            except Exception:
                pass
            return result

        @self.http_app.route('/send-peer', methods=['POST'],
                             auth_required=True)
        async def http_send_peer(headers, body):
            """Handle P2P message send — attempt direct P2P delivery,
            and then forward to tracker for DB storage."""
            try:
                data = json.loads(body if isinstance(body, str)
                                  else body.decode('utf-8'))
                target = data.get('target_username', data.get('target', ''))
                msg = data.get('message', data.get('content', ''))

                p2p_success = False
                if target and msg:
                    # 1. ATTEMPT DIRECT P2P DELIVERY (NODE -> NODE)
                    p2p_success = await peer_self.send_to_peer(target, msg)
                    
                    if p2p_success:
                        # Mark it as directly delivered so Tracker skips relay
                        data['delivered_p2p_directly'] = True
                    else:
                        data['delivered_p2p_directly'] = False

                    body = json.dumps(data)
                    
                    # Store in local UI state
                    peer_self.messages.append({
                        "from": peer_self.username,
                        "to": target,
                        "msg": msg,
                        "time": time.time(),
                        "via": "P2P" if p2p_success else "Tracker"
                    })
            except Exception as e:
                print("[Peer {}] Error in http_send_peer: {}".format(
                    peer_self.username, e))

            # 2. Forward to tracker for friendship check & DB storage
            result = await peer_self._async_forward_to_tracker(
                'POST', '/send-peer', body, headers)

            # 3. If P2P succeeded but tracker is unreachable,
            #    still return success so the UI shows delivery.
            try:
                res_data = json.loads(
                    result.decode('utf-8')
                    if isinstance(result, bytes) else result)
            except (json.JSONDecodeError, UnicodeDecodeError,
                    AttributeError):
                res_data = {}

            if p2p_success and res_data.get('status') != 'success':
                return json.dumps({
                    "status": "success",
                    "message": "Delivered via P2P (tracker offline)",
                    "peer_online": True
                }).encode('utf-8')

            return result

        @self.http_app.route('/connect-peer', methods=['POST'],
                             auth_required=True)
        async def http_connect_peer(headers, body):
            return await peer_self._async_forward_to_tracker(
                'POST', '/connect-peer', body, headers)

        # --- P2P Receive endpoint (for HTTP P2P messages) ---

        @self.http_app.route('/p2p-receive', methods=['POST'])
        def http_p2p_receive(headers, body):
            """Receive P2P message via HTTP."""
            try:
                data = json.loads(body if isinstance(body, str)
                                  else body.decode('utf-8'))
                from_user = data.get('from', data.get('from_user', ''))
                to_user = data.get('to', data.get('to_user', ''))
                msg = data.get('msg', data.get('message',
                               data.get('content', '')))

                if from_user and msg:
                    print("=" * 50)
                    print("  [Peer {}] RECEIVED P2P MESSAGE".format(
                        peer_self.username))
                    print("  From: '{}' (via HTTP)".format(from_user))
                    print("  Content: {}".format(msg[:200]))
                    print("=" * 50)

                    peer_self.messages.append({
                        "from": from_user,
                        "to": to_user,
                        "msg": msg,
                        "time": data.get('time', time.time()),
                        "via": "P2P-HTTP"
                    })
                    return json.dumps(
                        {"status": "success"}).encode('utf-8')
            except Exception as e:
                print("[Peer {}] p2p-receive error: {}".format(
                    peer_self.username, e))

            return json.dumps(
                {"status": "error"}).encode('utf-8')

        # --- Heartbeat ---

        @self.http_app.route('/heartbeat', methods=['POST'])
        def http_heartbeat(headers, body):
            return json.dumps({"status": "success"}).encode('utf-8')

    async def _async_forward_to_tracker(self, method, path, body,
                                         headers):
        """Forward a request to the Tracker (non-blocking).

        Uses ``run_in_executor`` so the blocking socket call does
        not stall other requests on the asyncio event loop.

        :param method (str): HTTP method.
        :param path (str): URL path on tracker.
        :param body (str or dict): Request body.
        :param headers (dict): Original request headers.
        :returns bytes: JSON response bytes.
        """
        if isinstance(body, str):
            try:
                body_dict = json.loads(body)
            except (json.JSONDecodeError, ValueError):
                body_dict = {}
        elif isinstance(body, dict):
            body_dict = body
        else:
            body_dict = {}

        # Forward using non-blocking executor so the event loop
        # remains free for other concurrent requests.
        client_cookie = self._extract_client_cookie(headers)
        client_auth = self._extract_client_auth(headers)
        result = await self._async_http_request(
            method, path, body_dict, client_cookie, client_auth)

        # Cache session from login response
        if path == '/login' and result.get('status') == 'success':
            self.session_id = result.get('session_id', '')

        return json.dumps(result).encode('utf-8')

    # ============================================================
    # Server startup
    # ============================================================

    async def start(self):
        """Start the peer node: P2P TCP server + HTTP UI server +
        periodic refresh."""

        print("=" * 60)
        print("  AsynChat Peer Node")
        print("  P2P TCP: {}:{}".format(self.ip, self.p2p_port))
        print("  HTTP UI: http://{}:{}".format(self.ip, self.http_port))
        print("  Tracker: {}:{}".format(
            self.tracker_host, self.tracker_port))
        print("  Status:  Waiting for user login via Web UI...")
        print("=" * 60)

        # Start P2P TCP server
        p2p_server = await asyncio.start_server(
            self.handle_incoming_peer, self.ip, self.p2p_port)
        print("[Node:{}] P2P TCP server started on port {}".format(
            self.p2p_port, self.p2p_port))

        # Start HTTP UI server
        async def http_handler(reader, writer):
            """Handle HTTP requests for the peer's web UI."""
            addr = writer.get_extra_info("peername")
            daemon = HttpAdapter(
                self.ip, self.http_port, None, addr,
                self.http_app.routes)
            await daemon.handle_client_coroutine(
                reader, writer, self.http_app.routes)

        http_server = await asyncio.start_server(
            http_handler, self.ip, self.http_port)
        print("[Node:{}] HTTP UI server started on port {} "
              "— Open http://localhost:{} in browser".format(
                  self.p2p_port, self.http_port, self.http_port))

        # Run all tasks concurrently
        await asyncio.gather(
            p2p_server.serve_forever(),
            http_server.serve_forever(),
            self.refresh_peers(),
        )


def create_peer(ip, port, tracker_host, tracker_port):
    """Entry point for creating and starting a peer node.

    :param ip (str): IP to bind on.
    :param port (int): P2P TCP port.
    :param tracker_host (str): Tracker IP.
    :param tracker_port (int): Tracker port.
    """
    peer = PeerNode(ip, port, tracker_host, tracker_port)
    asyncio.run(peer.start())

# KTTHERE
