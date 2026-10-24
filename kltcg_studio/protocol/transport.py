"""Serial / TCP transport behind one interface."""

import threading
import socket


try:
    import serial
    import serial.tools.list_ports
except ImportError:
    serial = None

# ===========================================================================
#  Transport layer - serial or TCP, same interface
# ===========================================================================
class Transport:
    def __init__(self):
        self.kind = None
        self.ser = None
        self.sock = None
        self.lock = threading.Lock()

    def open_serial(self, port, baud):
        if serial is None:
            raise RuntimeError("pyserial not installed. Run: pip install pyserial")
        self.ser = serial.Serial(port=port, baudrate=baud, bytesize=8,
                                  parity="N", stopbits=1, timeout=0.3)
        self.kind = "serial"

    def open_tcp(self, host, port):
        self.sock = socket.create_connection((host, port), timeout=5)
        self.sock.settimeout(0.3)
        self.kind = "tcp"

    def read(self):
        if self.kind == "serial" and self.ser:
            return self.ser.read(4096)
        if self.kind == "tcp" and self.sock:
            try:
                return self.sock.recv(4096)
            except socket.timeout:
                return b""
        return b""

    def write(self, data: bytes):
        with self.lock:
            if self.kind == "serial" and self.ser and self.ser.is_open:
                self.ser.write(data)
            elif self.kind == "tcp" and self.sock:
                self.sock.sendall(data)

    def close(self):
        with self.lock:
            try:
                if self.ser and self.ser.is_open:
                    self.ser.close()
            except Exception:
                pass
            try:
                if self.sock:
                    self.sock.close()
            except Exception:
                pass
        self.ser = self.sock = None
        self.kind = None

    @property
    def is_open(self):
        if self.kind == "serial":
            return bool(self.ser and self.ser.is_open)
        if self.kind == "tcp":
            return bool(self.sock)
        return False
