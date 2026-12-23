"""Terminal wire format after the HTTP upgrade, both directions: 1 byte type, 4 byte big-endian length, payload.
  d = terminal data, r = resize ("cols,rows"), x = exited (payload is the exit code)
"""
import struct


def frame(kind, payload):
    return kind + struct.pack('>I', len(payload)) + payload


class FrameReader:
    def __init__(self):
        self.buf = b''

    def feed(self, data):
        self.buf += data
        out = []
        while len(self.buf) >= 5:
            n = struct.unpack('>I', self.buf[1:5])[0]
            if len(self.buf) < 5 + n:
                break
            out.append((self.buf[:1], self.buf[5:5 + n]))
            self.buf = self.buf[5 + n:]
        return out
