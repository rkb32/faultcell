"""Bridge between the camera and the PLC. Call poll() once per bridge cycle with the PLC's trigger bit.

Handshake: xReady -> PLC sets the trigger -> xBusy -> xDone with data (or nError) -> PLC drops the trigger -> xReady.
Old data is wiped the moment a new trigger is seen. xPass can only be TRUE together with xDone and nError = 0."""
import math
import socket
import time
from dataclasses import dataclass, replace
from enum import IntEnum


class NError(IntEnum):
    NONE = 0
    COMMS = 1       # no connection, or the camera did not answer
    OFFLINE = 2     # triggered while the camera is offline
    TIMEOUT = 3     # no result in time
    BUSY = 4        # triggered while the camera was still working
    PROTOCOL = 5    # an answer that makes no sense
    FAULT = 6       # the camera reported an internal fault


@dataclass
class VisionFields:
    """Exactly the PLC structure."""
    xReady: bool = False
    xBusy: bool = False
    xDone: bool = False
    xPass: bool = False
    nCode: int = 0
    rX: float = 0.0
    rY: float = 0.0
    rAngle: float = 0.0
    nError: int = 0


class _Bad(Exception):
    pass


class VisionClient:
    def __init__(self, host="127.0.0.1", port=5300, result_timeout=4.0, socket_timeout=1.0):
        self.addr, self.result_timeout, self.socket_timeout = (host, port), result_timeout, socket_timeout
        self.fields, self.reason = VisionFields(), ""   # the reason is for the HMI text, not a PLC field
        self._sock, self._data, self._old, self._id, self._t0 = None, b"", False, None, 0.0

    def close(self):
        if self._sock:
            self._sock.close()
        self._sock, self._data = None, b""

    def command(self, line):
        """Sends one line and returns (status, {key: value})."""
        if self._sock is None:
            self._sock = socket.create_connection(self.addr, self.socket_timeout)
            self._sock.settimeout(self.socket_timeout)
            self._data = b""
        end = time.monotonic() + self.socket_timeout
        self._sock.sendall(line.encode("ascii") + b"\r\n")
        while b"\n" not in self._data:
            if time.monotonic() > end or len(self._data) > 1024:
                raise _Bad("no complete answer")
            chunk = self._sock.recv(1024)
            if not chunk:
                raise ConnectionError("camera closed the connection")
            self._data += chunk
        raw, self._data = self._data.split(b"\n", 1)
        words = raw.decode("ascii", "replace").split()
        try:
            return int(words[0]), dict(w.split("=", 1) for w in words[2:])
        except (IndexError, ValueError):
            raise _Bad(raw) from None

    def poll(self, xTrigger):
        rising, self._old = xTrigger and not self._old, xTrigger
        f = self.fields
        try:
            if rising:
                f = self.fields = VisionFields()
                self.reason, self._id, self._t0 = "", None, time.monotonic()
                self._trigger()
            elif not xTrigger:
                f = self.fields = VisionFields()
                self._id = None
                st, a = self.command("STATUS")
                if st != 200:
                    raise _Bad(st)
                f.xReady = a["online"] == "1" and a["busy"] == "0"
            elif self._id is not None:
                self._fetch()
        except (_Bad, KeyError, ValueError):
            self._fail(NError.PROTOCOL)
            self.close()        # start clean: a late answer must not be taken for the next one
        except OSError:
            self._fail(NError.COMMS)
            self.close()
        return self.fields

    def _fail(self, error):
        self.fields, self._id = VisionFields(nError=int(error)), None

    def _trigger(self):
        st, a = self.command("TRIG")
        if st == 202:
            self._id = int(a["id"])
            self.fields.xBusy = True
        elif st in (423, 409):
            self._fail(NError.OFFLINE if st == 423 else NError.BUSY)
        else:
            raise _Bad(st)

    def _fetch(self):
        st, a = self.command("RESULT")
        if int(a.get("id", -1)) != self._id:
            raise _Bad("result of another trigger")
        if st == 409:
            if time.monotonic() - self._t0 > self.result_timeout:
                self._fail(NError.TIMEOUT)
        elif st == 408:
            self._fail(NError.TIMEOUT)
        elif st == 500:
            self._fail(NError.FAULT)
        elif st == 200:
            x, y, ang, code = float(a["x"]), float(a["y"]), float(a["a"]), int(a["code"])
            if a["pass"] not in "01" or not all(map(math.isfinite, (x, y, ang))) or not 0 <= code <= 1023:
                raise _Bad(a)
            if a["pass"] == "1" and code == 0:
                raise _Bad("a pass without a code")
            self.reason, self._id = a["reason"], None
            self.fields = VisionFields(False, False, True, a["pass"] == "1", code, x, y, ang, 0)
        else:
            raise _Bad(st)

    def inspect(self, period=.01):
        """One whole handshake, for scripts and tests. Returns the fields as the PLC saw them at the end."""
        f = self.poll(True)
        while f.xBusy:
            time.sleep(period)
            f = self.poll(True)
        f = replace(f)
        self.poll(False)
        return f
