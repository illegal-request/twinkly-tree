"""Minimal stdlib-only client for the Twinkly local (LAN) API.

Covers: discovery, login, device info, LED mode, brightness, layout,
and real-time frame streaming over UDP.
"""
import base64
import json
import os
import socket
import time
import urllib.error
import urllib.request

DISCOVERY_PORT = 5555
RT_PORT = 7777


def discover(timeout=3.0):
    """Broadcast a discovery ping; return list of (ip, name)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.settimeout(0.5)
    found = {}
    end = time.time() + timeout
    while time.time() < end:
        sock.sendto(b"\x01discover", ("255.255.255.255", DISCOVERY_PORT))
        t_stop = time.time() + 1.0
        while time.time() < t_stop:
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                break
            if len(data) > 6 and data[4:6] == b"OK":
                name = data[6:].split(b"\x00")[0].decode(errors="replace")
                found[addr[0]] = name
    sock.close()
    return sorted(found.items())


class Twinkly:
    def __init__(self, host):
        self.host = host
        self.token = None
        self._token_bytes = None
        self._rt_version = None
        self.info = self._req("GET", "gestalt", auth=False)
        self.n = self.info["number_of_led"]
        self.profile = self.info.get("led_profile", "RGB")
        self.bpl = self.info.get("bytes_per_led", 4 if self.profile == "RGBW" else 3)

    # ---------- HTTP ----------
    def _req(self, method, path, body=None, auth=True):
        try:
            return self._req_once(method, path, body, auth)
        except urllib.error.HTTPError as e:
            # The controller allows one session at a time; another client
            # (the phone app, another script) logging in revokes ours.
            if e.code != 401 or not auth:
                raise
            self.token = None
            return self._req_once(method, path, body, auth)

    def _req_once(self, method, path, body=None, auth=True):
        url = f"http://{self.host}/xled/v1/{path}"
        if isinstance(body, (bytes, bytearray)):
            data, ctype = bytes(body), "application/octet-stream"
        else:
            data = json.dumps(body).encode() if body is not None else None
            ctype = "application/json"
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Content-Type", ctype)
        if auth:
            if self.token is None:
                self.login()
            req.add_header("X-Auth-Token", self.token)
        timeout = 120 if isinstance(body, (bytes, bytearray)) else 5  # uploads are big
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        return json.loads(raw) if raw else {}

    def login(self):
        challenge = base64.b64encode(os.urandom(32)).decode()
        r = self._req("POST", "login", {"challenge": challenge}, auth=False)
        self.token = r["authentication_token"]
        self._token_bytes = base64.b64decode(self.token)
        self._req("POST", "verify", {"challenge-response": r["challenge-response"]})

    def get(self, path):
        return self._req("GET", path)

    def post(self, path, body):
        return self._req("POST", path, body)

    # ---------- convenience ----------
    def firmware(self):
        return self._req("GET", "fw/version", auth=False).get("version", "0")

    def mode(self):
        return self.get("led/mode")

    def set_mode(self, mode):
        return self.post("led/mode", {"mode": mode})

    def brightness(self):
        return self.get("led/out/brightness")

    def set_brightness(self, pct):
        return self.post("led/out/brightness",
                         {"mode": "enabled", "type": "A", "value": int(pct)})

    def layout(self):
        return self.get("led/layout/full")

    # ---------- saved effects (movies) ----------
    def movies(self):
        return self.get("movies").get("movies", [])

    def upload_movie(self, name, unique_id, frames, fps):
        """Store frames (list of pixel lists) as a named effect and play it."""
        data = b"".join(self.encode(f) for f in frames)
        r = self.post("movies/new", {
            "name": name, "unique_id": unique_id, "descriptor_type": "rgb_raw",
            "leds_per_frame": self.n, "frames_number": len(frames), "fps": fps,
        })
        self.post("movies/full", data)
        movie_id = next(m["id"] for m in self.movies() if m["unique_id"] == unique_id)
        self.post("movies/current", {"id": movie_id})
        self.set_mode("movie")
        return r, movie_id

    # ---------- real-time streaming ----------
    def _pick_rt_version(self):
        def vt(s):
            return tuple(int(p) for p in s.split(".") if p.isdigit())
        fw = vt(self.firmware())
        if fw >= (2, 4, 22):
            return 3
        if fw >= (2, 4, 14):
            return 2
        return 1

    def start_rt(self):
        if self.token is None:
            self.login()
        self._rt_version = self._pick_rt_version()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.set_mode("rt")

    def keep_rt(self):
        """Re-assert real-time mode; re-logs in if our session was revoked.
        Call every few seconds while streaming."""
        if self.mode().get("mode") != "rt":
            self.set_mode("rt")

    def encode(self, pixels):
        """pixels: list of (r, g, b) floats/ints 0-255, length n."""
        out = bytearray()
        rgbw = self.bpl == 4
        for r, g, b in pixels:
            r, g, b = (max(0, min(255, int(c))) for c in (r, g, b))
            if rgbw:
                w = min(r, g, b)  # pull common white into the W channel
                out += bytes((w, r - w, g - w, b - w))
            else:
                out += bytes((r, g, b))
        return bytes(out)

    def send_frame(self, pixels):
        data = self.encode(pixels)
        tok = self._token_bytes
        dest = (self.host, RT_PORT)
        v = self._rt_version
        if v == 1:
            self._sock.sendto(b"\x01" + tok + bytes([self.n & 0xFF]) + data, dest)
        elif v == 2:
            self._sock.sendto(b"\x02" + tok + b"\x00" + data, dest)
        else:
            for i in range(0, len(data), 900):
                self._sock.sendto(b"\x03" + tok + b"\x00\x00" + bytes([i // 900])
                                  + data[i:i + 900], dest)
