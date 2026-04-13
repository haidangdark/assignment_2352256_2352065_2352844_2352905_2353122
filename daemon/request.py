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
daemon.request
~~~~~~~~~~~~~~~~~

This module provides a Request object to manage and persist
request settings (cookies, auth, proxies).
"""
from .dictionary import CaseInsensitiveDict
import base64


class Request():
    """The fully mutable "class" `Request <Request>` object,
    containing the exact bytes that will be sent to the server.

    Instances are generated from a "class" `Request <Request>` object, and
    should not be instantiated manually; doing so may produce undesirable
    effects.

    Usage::

      >>> import deamon.request
      >>> req = request.Request()
      ## Incoming message obtain aka. incoming_msg
      >>> r = req.prepare(incoming_msg)
      >>> r
      <Request>
    """
    __attrs__ = [
        "method",
        "url",
        "headers",
        "body",
        "_raw_headers",
        "_raw_body",
        "reason",
        "cookies",
        "body",
        "routes",
        "hook",
        "auth_required",
        "auth",
    ]

    def __init__(self):
        #: HTTP verb to send to the server.
        self.method = None
        #: HTTP URL to send the request to.
        self.url = None
        #: dictionary of HTTP headers.
        self.headers = {}
        #: HTTP path
        self.path = None
        # The cookies set used to create Cookie header
        self.cookies = {}
        #: request body to send to the server.
        self.body = None
        # The raw header
        self._raw_headers = None
        #: The raw body
        self._raw_body = None
        #: Routes
        self.routes = {}
        #: Hook point for routed mapped-path
        self.hook = None
        #: HTTP version
        self.version = None
        #: Whether authentication is required for this request
        self.auth_required = False
        #: Parsed authentication credentials (user, password) tuple or None
        self.auth = None

    def extract_request_line(self, request):
        """Extract method, path and version from the HTTP request line."""
        try:
            lines = request.splitlines()
            if not lines:
                return None, None, None
            first_line = lines[0]
            parts = first_line.split()
            if len(parts) != 3:
                return None, None, None
            method, path, version = parts

            if path == '/':
                path = '/index.html'
        except Exception:
            return None, None, None

        return method, path, version

    def prepare_headers(self, request):
        """Prepares the given HTTP headers."""
        lines = request.split('\r\n')
        headers = {}
        for line in lines[1:]:
            if ': ' in line:
                key, val = line.split(': ', 1)
                headers[key.lower()] = val
        return headers

    def fetch_headers_body(self, request):
        """Split request into header section and body section."""
        parts = request.split("\r\n\r\n", 1)

        _headers = parts[0]
        _body = parts[1] if len(parts) > 1 else ""
        return _headers, _body

    def prepare(self, request, routes=None):
        """Prepares the entire request with the given parameters."""

        # Prepare the request line from the request header
        print("[Request] prepare request msg {}".format(
            request[:200] if len(request) > 200 else request))
        self.method, self.path, self.version = self.extract_request_line(
            request)
        if not self.method:
            return

        # Normalize path: strip trailing slash (except root and /index.html)
        if (self.path and self.path != '/'
                and self.path != '/index.html'
                and self.path.endswith('/')):
            self.path = self.path.rstrip('/')

        print("[Request] {} path {} version {}".format(
            self.method, self.path, self.version))

        #
        # @bksysnet Preapring the webapp hook with AsynapRous instance
        # The default behaviour with HTTP server is empty routed
        #
        # Parse headers and body properly before accessing them
        _headers_raw, self._raw_body = self.fetch_headers_body(request)
        self.headers = self.prepare_headers(_headers_raw)
        self.body = self._raw_body
        self._raw_headers = _headers_raw

        if routes is not None and routes != {}:
            self.routes = routes
            print("[Request] Routing METHOD {} path {}".format(
                self.method, self.path))
            self.hook = routes.get((self.method, self.path))

            # Extract auth_required from the original function's metadata
            if self.hook:
                orig_func = self.hook
                if hasattr(self.hook, '__wrapped__'):
                    orig_func = self.hook.__wrapped__
                self.auth_required = getattr(
                    orig_func, '_auth_required', False)

            print("[Request] Hook matched: {}, auth_required={}".format(
                self.hook, self.auth_required))

        # Parse cookies from Cookie header
        self.prepare_cookies(self.headers.get('cookie', ''))

        # Parse Authorization header (RFC 7235 / RFC 2617)
        self.prepare_auth(self.headers.get('authorization', ''))

        return

    def prepare_body(self, data, files=None, json_data=None):
        """Prepare the request body."""
        if data:
            self.body = data
        self.prepare_content_length(self.body)
        return

    def prepare_content_length(self, body):
        """Prepare Content-Length header."""
        if self.headers is None:
            self.headers = {}
        if body:
            self.headers["content-length"] = str(len(body))
        else:
            self.headers["content-length"] = "0"
        return

    def prepare_auth(self, auth_header, url=""):
        """Parse Authorization header (Basic auth per RFC 7235).

        :param auth_header (str): Value of the Authorization header.
        :param url (str): Optional URL for auth extraction.
        """
        self.auth = None
        if auth_header:
            parts = auth_header.split()
            if len(parts) == 2:
                if parts[0].lower() == "basic":
                    try:
                        decoded = base64.b64decode(parts[1]).decode("utf-8")
                        if ":" in decoded:
                            user, password = decoded.split(":", 1)
                            self.auth = (user, password)
                    except Exception:
                        pass
                elif parts[0].lower() == "bearer":
                    self.auth = parts[1]
        return

    def prepare_cookies(self, cookies_str):
        """Parse Cookie header into cookies dict (RFC 6265).

        :param cookies_str (str): Raw Cookie header value.
        """
        self.cookies = {}
        if cookies_str:
            for pair in cookies_str.split(';'):
                pair = pair.strip()
                if '=' in pair:
                    key, value = pair.split('=', 1)
                    self.cookies[key.strip()] = value.strip()
        if self.cookies:
            print("[Request] RFC 6265 Cookie parsed: {}".format(
                ", ".join("{}={}...".format(
                    k, v[:8]) for k, v in self.cookies.items())))
        return
