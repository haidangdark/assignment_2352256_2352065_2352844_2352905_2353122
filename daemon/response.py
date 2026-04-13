#
# Copyright (C) 2026 pdnguyen of HCMC University of Technology VNU-HCM.
# All rights reserved.
# This file is part of the CO3093/CO3094 course.
#
# AsynApRous release
#
# The authors hereby grant to Licensee personal permission to use
# and modify the Licensed Source Code for the sole purpose of studying
# while attending the course
#

"""
daemon.response
~~~~~~~~~~~~~~~~~

This module provides a :class: `Response <Response>` object to manage and persist
response settings (cookies, auth, proxies), and to construct HTTP responses
based on incoming requests.

The current version supports MIME type detection, content loading and header formatting
"""
import datetime
import os
import json
import mimetypes
from .dictionary import CaseInsensitiveDict

BASE_DIR = ""


class Response():
    """The :class:`Response <Response>` object, which contains a
    server's response to an HTTP request.

    Instances are generated from a :class:`Request <Request>` object, and
    should not be instantiated manually; doing so may produce undesirable
    effects.

    :class:`Response <Response>` object encapsulates headers, content,
    status code, cookies, and metadata related to the request-response cycle.
    It is used to construct and serve HTTP responses in a custom web server.

    :attrs status_code (int): HTTP status code (e.g., 200, 404).
    :attrs headers (dict): dictionary of response headers.
    :attrs url (str): url of the response.
    :attrsencoding (str): encoding used for decoding response content.
    :attrs history (list): list of previous Response objects (for redirects).
    :attrs reason (str): textual reason for the status code (e.g., "OK", "Not Found").
    :attrs cookies (CaseInsensitiveDict): response cookies.
    :attrs elapsed (datetime.timedelta): time taken to complete the request.
    :attrs request (PreparedRequest): the original request object.

    Usage::

      >>> import Response
      >>> resp = Response()
      >>> resp.build_response(req)
      >>> resp
      <Response>
    """

    __attrs__ = [
        "_content",
        "_header",
        "status_code",
        "method",
        "headers",
        "url",
        "history",
        "encoding",
        "reason",
        "cookies",
        "elapsed",
        "request",
        "body",
        "reason",
    ]

    def __init__(self, request=None):
        """
        Initializes a new :class:`Response <Response>` object.

        : params request : The originating request object.
        """

        self._content = False
        self._content_consumed = False
        self._next = None

        #: Integer Code of responded HTTP Status, e.g. 404 or 200.
        self.status_code = None

        #: Case-insensitive Dictionary of Response Headers.
        #: For example, ``headers['content-type']`` will return the
        #: value of a ``'Content-Type'`` response header.
        self.headers = {}

        #: URL location of Response.
        self.url = None

        #: Encoding to decode with when accessing response text.
        self.encoding = None

        #: A list of :class:`Response <Response>` objects from
        #: the history of the Request.
        self.history = []

        #: Textual reason of responded HTTP Status, e.g. "Not Found" or "OK".
        self.reason = None

        #: A of Cookies the response headers.
        self.cookies = CaseInsensitiveDict()

        #: The amount of time elapsed between sending the request
        self.elapsed = datetime.timedelta(0)

        #: The :class:`PreparedRequest <PreparedRequest>` object to which this
        #: is a response.
        self.request = None

        #: Extra headers to inject (e.g. Set-Cookie)
        self.extra_headers = {}

    def get_mime_type(self, path):
        """
        Determines the MIME type of a file based on its path.

        "params path (str): Path to the file.

        :rtype str: MIME type string (e.g., 'text/html', 'image/png').
        """

        try:
            mime_type, _ = mimetypes.guess_type(path)
        except Exception:
            return 'application/octet-stream'
        return mime_type or 'application/octet-stream'

    def prepare_content_type(self, mime_type='text/html'):
        """
        Prepares the Content-Type header and determines the base directory
        for serving the file based on its MIME type.

        :params mime_type (str): MIME type of the requested resource.

        :rtype str: Base directory path for locating the resource.

        :raises ValueError: If the MIME type is unsupported.
        """

        base_dir = ""

        # Validate header attr existence
        if not hasattr(self, "headers") or self.headers is None:
            self.headers = {}

        # Processing mime_type based on main_type and sub_type
        main_type, sub_type = mime_type.split('/', 1)
        print("[Response] Processing main_type={} sub_type={}".format(
            main_type, sub_type))
        if main_type == 'text':
            self.headers['Content-Type'] = 'text/{}'.format(sub_type)
            if sub_type == 'plain' or sub_type == 'css':
                base_dir = BASE_DIR + "static/"
            elif sub_type == 'html':
                base_dir = BASE_DIR + "www/"
            elif sub_type == 'javascript':
                base_dir = BASE_DIR + "static/"
            else:
                base_dir = BASE_DIR + "static/"
        elif main_type == 'image':
            base_dir = BASE_DIR + "static/"
            self.headers['Content-Type'] = 'image/{}'.format(sub_type)
        elif main_type == 'application':
            if sub_type == 'javascript':
                base_dir = BASE_DIR + "static/"
                self.headers['Content-Type'] = 'application/javascript'
            else:
                base_dir = BASE_DIR + "apps/"
                self.headers['Content-Type'] = 'application/{}'.format(
                    sub_type)
        #
        #  TODO: process other mime_type
        #        application/xml
        #        application/zip
        #        ...
        #        text/csv
        #        text/xml
        #        ...
        #        video/mp4
        #        video/mpeg
        #        ...
        #
        elif main_type == 'video':
            base_dir = BASE_DIR + "static/"
            self.headers['Content-Type'] = 'video/{}'.format(sub_type)
        elif main_type == 'audio':
            base_dir = BASE_DIR + "static/"
            self.headers['Content-Type'] = 'audio/{}'.format(sub_type)
        elif main_type == 'font':
            base_dir = BASE_DIR + "static/"
            self.headers['Content-Type'] = 'font/{}'.format(sub_type)
        else:
            raise ValueError(
                "Invalid MEME type: main_type={} sub_type={}".format(
                    main_type, sub_type))

        return base_dir

    def build_content(self, path, base_dir):
        """
        Loads the objects file from storage space.

        :params path (str): relative path to the file.
        :params base_dir (str): base directory where the file is located.

        :rtype tuple: (int, bytes) representing content length and content data.
        """

        filepath = os.path.join(base_dir, path.lstrip('/'))

        print("[Response] Serving the object at location {}".format(filepath))
        try:
            with open(filepath, "rb") as f:
                content = f.read()
        except Exception as e:
            print("[Response] build_content exception: {}".format(e))
            return -1, b""
        return len(content), content

    def build_response_header(self, request, content_length=0):
        """
        Constructs the HTTP response headers based on the class:`Request <Request>
        and internal attributes.

        :params request (class:`Request <Request>`): incoming request object.
        :params content_length (int): Size of the response content body.

        :rtypes bytes: encoded HTTP response header.
        """
        reqhdr = request.headers if request.headers else {}

        # Build dynamic headers
        headers = {
            "Accept": "{}".format(
                reqhdr.get("accept", "application/json")),
            "Accept-Language": "{}".format(
                reqhdr.get("accept-language", "en-US,en;q=0.9")),
            "Cache-Control": "no-cache",
            "Content-Type": "{}".format(
                self.headers.get('Content-Type', 'text/html')),
            "Content-Length": "{}".format(content_length),
            "Date": "{}".format(
                datetime.datetime.utcnow().strftime(
                    "%a, %d %b %Y %H:%M:%S GMT")),
            "Connection": "close",
            "Server": "AsynapRous/1.0",
        }

        # Add extra headers (e.g. Set-Cookie, WWW-Authenticate)
        for k, v in self.extra_headers.items():
            headers[k] = v

        # Build formatted header string
        fmt_header = "HTTP/1.1 {} {}\r\n".format(
            self.status_code or 200,
            self.reason or "OK"
        )
        for key, value in headers.items():
            fmt_header += "{}: {}\r\n".format(key, value)

        # Include Set-Cookie if any cookies have been generated
        for ck, cv in self.cookies.items():
            fmt_header += "Set-Cookie: {}={}; Path=/\r\n".format(ck, cv)

        fmt_header += "\r\n"

        return fmt_header.encode('utf-8')

    def build_notfound(self):
        """
        Constructs a standard 404 Not Found HTTP response.

        :rtype bytes: Encoded 404 response.
        """

        return (
            "HTTP/1.1 404 Not Found\r\n"
            "Accept-Ranges: bytes\r\n"
            "Content-Type: text/html\r\n"
            "Content-Length: 13\r\n"
            "Cache-Control: max-age=86000\r\n"
            "Connection: close\r\n"
            "\r\n"
            "404 Not Found"
        ).encode('utf-8')

    def build_json_api_response(self, json_bytes, status_code=200,
                                reason="OK", extra_headers=None):
        """Build a complete HTTP response for JSON API data."""
        self.status_code = status_code
        self.reason = reason
        if extra_headers:
            self.extra_headers.update(extra_headers)
        self.headers['Content-Type'] = 'application/json'

        header_str = "HTTP/1.1 {} {}\r\n".format(status_code, reason)
        header_str += "Content-Type: application/json\r\n"
        header_str += "Content-Length: {}\r\n".format(len(json_bytes))
        header_str += "Connection: close\r\n"
        header_str += "Cache-Control: no-cache\r\n"
        header_str += "Date: {}\r\n".format(
            datetime.datetime.utcnow().strftime(
                "%a, %d %b %Y %H:%M:%S GMT"))
        header_str += "Server: AsynapRous/1.0\r\n"
        # Add extra headers
        if extra_headers:
            for k, v in extra_headers.items():
                header_str += "{}: {}\r\n".format(k, v)
        header_str += ("Access-Control-Allow-Origin: *\r\n"
                       "Access-Control-Allow-Headers: "
                       "Content-Type, Authorization, Cookie\r\n"
                       "Access-Control-Allow-Methods: "
                       "GET, POST, PUT, DELETE, OPTIONS\r\n")
        header_str += "\r\n"

        return header_str.encode('utf-8') + json_bytes

    def build_redirect(self, location, extra_headers=None):
        """Build a 302 redirect response."""
        header_str = "HTTP/1.1 302 Found\r\n"
        header_str += "Location: {}\r\n".format(location)
        header_str += "Content-Length: 0\r\n"
        header_str += "Connection: close\r\n"
        if extra_headers:
            for k, v in extra_headers.items():
                header_str += "{}: {}\r\n".format(k, v)
        header_str += "\r\n"
        return header_str.encode('utf-8')

    def build_unauthorized(self):
        """Build a 401 Unauthorized response with WWW-Authenticate header
        (RFC 7235)."""
        body = b'{"error": "Unauthorized. Please login."}'
        header_str = "HTTP/1.1 401 Unauthorized\r\n"
        header_str += 'WWW-Authenticate: Basic realm="AsynapRous"\r\n'
        header_str += "Content-Type: application/json\r\n"
        header_str += "Content-Length: {}\r\n".format(len(body))
        header_str += "Connection: close\r\n"
        header_str += "\r\n"
        return header_str.encode('utf-8') + body

    def build_forbidden(self):
        """Build a 403 Forbidden response."""
        body = b'{"error": "Forbidden. Access denied."}'
        header_str = "HTTP/1.1 403 Forbidden\r\n"
        header_str += "Content-Type: application/json\r\n"
        header_str += "Content-Length: {}\r\n".format(len(body))
        header_str += "Connection: close\r\n"
        header_str += "\r\n"
        return header_str.encode('utf-8') + body

    def build_response(self, request, envelop_content=None):
        """
        Builds a full HTTP response including headers and content based
        on the request.

        If envelop_content is provided (from a route handler), it is used
        as the response body. Otherwise, a static file is served.

        :params request (class:`Request <Request>`): incoming request object.
        :params envelop_content: Handler output (bytes/str) or None.

        :rtype bytes: complete HTTP response using prepared headers and content.
        """
        print("[Response] Start build response with req {}".format(request))

        path = request.path or ""

        # Auth check in response layer (defense in depth)
        if (getattr(request, 'auth_required', False)
                and not request.auth
                and not request.cookies.get("session_id")):
            return self.build_unauthorized()

        mime_type = self.get_mime_type(path)
        print("[Response] {} path {} mime_type {}".format(
            request.method, request.path, mime_type))

        base_dir = ""

        # If HTML, parse and serve embedded objects
        if path.endswith('.html') or mime_type == 'text/html':
            base_dir = self.prepare_content_type(mime_type='text/html')
        elif mime_type == 'text/css':
            base_dir = self.prepare_content_type(mime_type='text/css')
        elif (envelop_content is not None
              or mime_type == 'application/json'
              or mime_type == 'application/octet-stream'):
            base_dir = self.prepare_content_type(
                mime_type='application/json')
        elif (mime_type == 'application/javascript'
              or mime_type == 'text/javascript'):
            base_dir = self.prepare_content_type(
                mime_type='application/javascript')
        elif mime_type and mime_type.startswith('image/'):
            base_dir = self.prepare_content_type(mime_type=mime_type)
        elif mime_type == 'text/plain':
            base_dir = self.prepare_content_type(mime_type='text/plain')
        elif mime_type and mime_type.startswith('font/'):
            base_dir = self.prepare_content_type(mime_type=mime_type)
        elif path.endswith('.ico'):
            base_dir = self.prepare_content_type(mime_type='image/x-icon')
        else:
            return self.build_notfound()

        # If we have envelop_content from a route handler, use it
        if envelop_content is not None:
            self._content = envelop_content

            # Auto-set session cookie if session_id is in response JSON
            # This implements RFC 6265 cookie-based session management
            try:
                test_str = (envelop_content
                            if isinstance(envelop_content, str)
                            else envelop_content.decode('utf-8'))
                data = json.loads(test_str)
                if isinstance(data, dict) and "session_id" in data:
                    self.cookies["session_id"] = data["session_id"]
            except Exception:
                pass

            if isinstance(self._content, str):
                self._content = self._content.encode('utf-8')
        else:
            content_length, content = self.build_content(path, base_dir)
            if content_length < 0:
                return self.build_notfound()
            self._content = content

        self.status_code = 200
        self.reason = "OK"
        self._header = self.build_response_header(
            request, len(self._content))

        return self._header + self._content
