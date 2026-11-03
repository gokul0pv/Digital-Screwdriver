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
        # serial_for_url takes COM names and pyserial URLs (socket://...)
        self.ser = serial.serial_for_url(port, baudrate=baud, bytesize=8,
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
                data = self.sock.recv(4096)
            except socket.timeout:
                return b""
            if not data:                   # the other end closed the link
                raise ConnectionError("connection closed by the controller")
            return data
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
