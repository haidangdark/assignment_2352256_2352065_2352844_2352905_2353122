#
# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM.
# All rights reserved.
# This file is part of the CO3093/CO3094 course.
#
# AsynapRous release
#
# The authors hereby grant to Licensee personal permission to use
# and modify the Licensed Source Code for the sole purpose of studying
# while attending the course
#

"""
daemon.httpadapter
~~~~~~~~~~~~~~~~~

This module provides a http adapter object to manage and persist
http settings (headers, bodies). The adapter supports both
raw URL paths and RESTful route definitions, and integrates with
Request and Response objects to handle client-server communication.
"""

from .request import Request
from .response import Response
from .dictionary import CaseInsensitiveDict

import asyncio
import inspect
import json


class HttpAdapter:
    """
    A mutable :class:`HTTP adapter <HTTP adapter>` for managing client connections
    and routing requests.

    The `HttpAdapter` class encapsulates the logic for receiving HTTP requests,
    dispatching them to appropriate route handlers, and constructing responses.
    It supports RESTful routing via hooks and integrates with :class:`Request <Request>`
    and :class:`Response <Response>` objects for full request lifecycle management.

    Attributes:
        ip (str): IP address of the client.
        port (int): Port number of the client.
        conn (socket): Active socket connection.
        connaddr (tuple): Address of the connected client.
        routes (dict): Mapping of route paths to handler functions.
        request (Request): Request object for parsing incoming data.
        response (Response): Response object for building and sending replies.
    """

    __attrs__ = [
        "ip",
        "port",
        "conn",
        "connaddr",
        "routes",
        "request",
        "response",
    ]

    def __init__(self, ip, port, conn, connaddr, routes):
        """
        Initialize a new HttpAdapter instance.

        :param ip (str): IP address of the client.
        :param port (int): Port number of the client.
        :param conn (socket): Active socket connection.
        :param connaddr (tuple): Address of the connected client.
        :param routes (dict): Mapping of route paths to handler functions.
        """

        #: IP address.
        self.ip = ip
        #: Port.
        self.port = port
        #: Connection
        self.conn = conn
        #: Conndection address
        self.connaddr = connaddr
        #: Routes
        self.routes = routes
        #: Request
        self.request = Request()
        #: Response
        self.response = Response()

    def handle_client(self, conn, addr, routes):
        """
        Handle an incoming client connection (synchronous).

        This method reads the full request (headers + body based on
        Content-Length), prepares the request object, checks authentication
        if required, invokes the appropriate route handler, builds the
        response, and sends it back to the client.

        :param conn (socket): The client socket connection.
        :param addr (tuple): The client's address.
        :param routes (dict): The route mapping for dispatching requests.
        """

        # Connection handler.
        self.conn = conn
        # Connection address.
        self.connaddr = addr
        # Request handler
        req = self.request
        # Response handler
        resp = self.response

        # Read full request with Content-Length awareness
        try:
            msg_bytes = b""
            while True:
                try:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    msg_bytes += chunk
                    if b'\r\n\r\n' in msg_bytes:
                        break
                except BlockingIOError:
                    continue

            if not msg_bytes:
                conn.close()
                return

            # Read remaining body based on Content-Length
            headers_part = msg_bytes.split(b'\r\n\r\n', 1)[0]
            body_part = msg_bytes.split(
                b'\r\n\r\n', 1)[1] if b'\r\n\r\n' in msg_bytes else b""
            content_length = 0
            for line in headers_part.split(b'\r\n'):
                if line.lower().startswith(b'content-length:'):
                    content_length = int(line.split(b':', 1)[1].strip())
                    break

            while len(body_part) < content_length:
                try:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    body_part += chunk
                    msg_bytes += chunk
                except BlockingIOError:
                    continue

        except Exception as e:
            print("[HttpAdapter] Error reading from socket: {}".format(e))
            conn.close()
            return

        msg = msg_bytes.decode('utf-8', errors='ignore')
        req.prepare(msg, routes)
        print("[HttpAdapter] Invoke handle_client connection {}".format(addr))

        # --- AUTH CHECK (RFC 6265 Cookie-based session) ---
        # Look for session cookie: peer_session_<port> or session_id
        envelop_content = None
        session_cookie = None
        session_cookie_name = None
        for ck_name, ck_val in req.cookies.items():
            if ck_name.startswith('peer_session_') or ck_name == 'session_id':
                session_cookie = ck_val
                session_cookie_name = ck_name
                break
        if req.auth_required:
            if session_cookie:
                print("[HttpAdapter] RFC 6265 Auth OK — "
                      "Cookie {}={} for {}".format(
                          session_cookie_name,
                          session_cookie[:12] + '...', req.path))
            else:
                print("[HttpAdapter] 401 Unauthorized for {} — "
                      "no session Cookie (RFC 6265)".format(req.path))
        if req.auth_required and not session_cookie:
            response = resp.build_unauthorized()
        else:
            # Handle request hook
            if req.hook:
                try:
                    envelop_content = req.hook(
                        headers=req.headers, body=req.body)
                except Exception as e:
                    print("[HttpAdapter] Hook error: {}".format(e))
                    import traceback
                    traceback.print_exc()
                    envelop_content = json.dumps(
                        {"error": str(e)}).encode('utf-8')

            response = resp.build_response(
                req, envelop_content=envelop_content)

            # If handler returned a pre-built HTTP response
            # (e.g. a 302 redirect), use it directly.
            if (isinstance(envelop_content, bytes)
                    and envelop_content.startswith(b'HTTP/')):
                response = envelop_content

        try:
            conn.sendall(response)
        except Exception as e:
            print("[HttpAdapter] Error sending response: {}".format(e))
        conn.close()

    async def handle_client_coroutine(self, reader, writer, routes=None):
        """
        Handle an incoming client connection asynchronously.

        This method reads the full request (headers + body based on
        Content-Length), prepares the request object, checks authentication,
        invokes the appropriate route handler, builds the response,
        and sends it back to the client.

        :param reader (StreamReader): Stream reader wrapper.
        :param writer (StreamWriter): Stream writer wrapper.
        :param routes (dict): The route mapping for dispatching requests.
        """
        # Request handler
        req = Request()
        # Response handler
        resp = Response()

        addr = writer.get_extra_info("peername")
        print("[HttpAdapter] Invoke handle_client_coroutine "
              "connection {})".format(addr))

        # Read Headers with Content-Length awareness
        try:
            msg_bytes = b""
            while True:
                chunk = await asyncio.wait_for(
                    reader.read(4096), timeout=30.0)
                if not chunk:
                    break
                msg_bytes += chunk
                if b'\r\n\r\n' in msg_bytes:
                    break

            if not msg_bytes:
                writer.close()
                return

            # Read remaining body based on Content-Length
            headers_part = msg_bytes.split(b'\r\n\r\n', 1)[0]
            body_part = (msg_bytes.split(b'\r\n\r\n', 1)[1]
                         if b'\r\n\r\n' in msg_bytes else b"")
            content_length = 0
            for line in headers_part.split(b'\r\n'):
                if line.lower().startswith(b'content-length:'):
                    content_length = int(line.split(b':', 1)[1].strip())
                    break

            while len(body_part) < content_length:
                chunk = await asyncio.wait_for(
                    reader.read(4096), timeout=30.0)
                if not chunk:
                    break
                body_part += chunk
                msg_bytes += chunk

        except asyncio.TimeoutError:
            print("[HttpAdapter] Timeout reading from {}".format(addr))
            writer.close()
            return
        except Exception as e:
            print("[HttpAdapter] Error reading from {}: {}".format(addr, e))
            writer.close()
            return

        req.prepare(msg_bytes.decode("utf-8", errors='ignore'),
                    routes=routes or self.routes or {})

        # --- AUTH CHECK (RFC 6265 Cookie-based session) ---
        envelop_content = None
        session_cookie = None
        session_cookie_name = None
        for ck_name, ck_val in req.cookies.items():
            if ck_name.startswith('peer_session_') or ck_name == 'session_id':
                session_cookie = ck_val
                session_cookie_name = ck_name
                break
        if req.auth_required:
            if session_cookie:
                print("[HttpAdapter] RFC 6265 Auth OK — "
                      "Cookie {}={} for {}".format(
                          session_cookie_name,
                          session_cookie[:12] + '...', req.path))
            else:
                print("[HttpAdapter] 401 Unauthorized (Async) for {} — "
                      "no session Cookie (RFC 6265)".format(req.path))
        if req.auth_required and not session_cookie:
            response = resp.build_unauthorized()
        else:
            # Handle request hook
            if req.hook:
                try:
                    handler = req.hook
                    if inspect.iscoroutinefunction(handler):
                        envelop_content = await handler(
                            headers=req.headers, body=req.body)
                    else:
                        envelop_content = handler(
                            headers=req.headers, body=req.body)
                except Exception as e:
                    print("[HttpAdapter] Hook error: {}".format(e))
                    import traceback
                    traceback.print_exc()
                    envelop_content = json.dumps(
                        {"error": str(e)}).encode('utf-8')

            response = resp.build_response(
                req, envelop_content=envelop_content)

            # If handler returned a pre-built HTTP response
            # (e.g. a 302 redirect), use it directly.
            if (isinstance(envelop_content, bytes)
                    and envelop_content.startswith(b'HTTP/')):
                response = envelop_content

        # Send response
        try:
            writer.write(response)
            await writer.drain()
        except Exception as e:
            print("[HttpAdapter] Error writing response: {}".format(e))
        finally:
            writer.close()

    @property
    def extract_cookies(self):
        """
        Build cookies from the :class:`Request <Request>` headers.

        :rtype: cookies - A dictionary of cookie key-value pairs.
        """
        cookies = {}
        if self.request and self.request.headers:
            cookie_str = self.request.headers.get('cookie', '')
            if cookie_str:
                for pair in cookie_str.split(';'):
                    pair = pair.strip()
                    if '=' in pair:
                        key, value = pair.split('=', 1)
                        cookies[key.strip()] = value.strip()
        return cookies

    def build_response(self, req, resp):
        """Builds a :class:`Response <Response>` object

        :param req: The :class:`Request <Request>` used to generate the response.
        :param resp: The  response object.
        :rtype: Response
        """
        response = Response()

        response.raw = resp
        response.reason = (response.raw.reason
                           if hasattr(response.raw, 'reason') else "OK")

        if isinstance(req.url, bytes):
            response.url = req.url.decode("utf-8")
        else:
            response.url = req.url

        # Add new cookies from the server.
        response.cookies = self.extract_cookies

        # Give the Response some context.
        response.request = req
        response.connection = self

        return response

    def build_json_response(self, req, resp):
        """Builds a :class:`Response <Response>` object from JSON data

        :param req: The :class:`Request <Request>` used to generate the response.
        :param resp: The  response object.
        :rtype: Response
        """
        response = Response(req)

        # Set encoding.
        response.raw = resp

        if isinstance(req.url, bytes):
            response.url = req.url.decode("utf-8")
        else:
            response.url = req.url

        # Give the Response some context.
        response.request = req
        response.connection = self

        return response

    def add_headers(self, request):
        """
        Add headers to the request.

        This method is intended to be overridden by subclasses to inject
        custom headers. It does nothing by default.


        :param request: :class:`Request <Request>` to add headers to.
        """
        pass

    def build_proxy_headers(self, proxy):
        """Returns a dictionary of the headers to add to any request sent
        through a proxy.

        :class:`HttpAdapter <HttpAdapter>`.

        :param proxy: The url of the proxy being used for this request.
        :rtype: dict
        """
        headers = {}
        #
        # TODO: build your authentication here
        #       username, password =...
        # we provide dummy auth here
        #
        username, password = ("user1", "password")

        if username:
            headers["Proxy-Authorization"] = (username, password)

        return headers