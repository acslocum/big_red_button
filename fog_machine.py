import threading
import time

import serial
import serial.tools.list_ports

CH340_VID = 0x1A86
CH340_PID = 0x7523

class FogMachine():
    """Relay on a CH340 USB serial port that switches the fog machine.

    The port is only open while it's in use: each smoke run (on, wait, off)
    opens a fresh connection and closes it afterwards.
    """

    def __init__(self, port : str = None, attempts : int = 5):
        self.on_bytes =  b'\xa0\x01\x01\xa2'  # A0 01 01 A2
        self.off_bytes = b'\xa0\x01\x00\xa1'  # A0 01 00 A1
        self.port_name : str = port
        self.serial : serial.Serial = None
        self.smoke_thread : threading.Thread = None
        self.attempts : int = attempts  # tries per on/off command before giving up
        # one connection at a time: a smoke run and a separate on/off command never overlap
        self.lock = threading.Lock()

    def _connect(self):
        if self.serial is None:
            self.serial = serial.Serial(self.port_name, 9600)  # opens the port
            time.sleep(0.02)

    def _disconnect(self):
        if self.serial is not None:
            try:
                self.serial.close()
            except Exception as e:
                print(f'Got exception closing {self.port_name}: {e}')
            self.serial = None

    def _send(self, data : bytes) -> bool:
        """Write one command, reconnecting and retrying up to self.attempts times.

        Prints one line if every attempt fails; returns whether it was sent.
        """
        delay = 0.02
        last_error = None
        for _ in range(self.attempts):
            try:
                self._connect()
                if self.serial.write(data) == len(data):
                    self.serial.flush()
                    time.sleep(delay)
                    return True
                last_error = "incomplete write"
            except Exception as e:
                last_error = e
            # start over with a fresh connection on the next try
            self._disconnect()
            time.sleep(delay)
        command = "on" if data == self.on_bytes else "off"
        print(f'fog machine: "{command}" failed after {self.attempts} attempts on {self.port_name} ({last_error})')
        return False

    def _report_not_responding(self):
        print(f'fog machine: not responding on {self.port_name}. '
              f'Unplug and replug its USB cable. (Switching the fog machine can upset the relay board.)')

    def closeRelay(self, on : bool) -> bool:
        """Send a single on or off command over its own connection. Returns whether it was sent."""
        if not isinstance(on, bool) or self.port_name is None:
            return False
        with self.lock:
            try:
                sent = self._send(self.on_bytes if on else self.off_bytes)
            finally:
                self._disconnect()
        if not sent:
            self._report_not_responding()
        return sent

    def produceSmoke(self, dur_ms : int = 1000) -> bool:
        """Relay on, wait, relay off, all over one connection that is closed afterwards.

        Returns whether both commands were sent.
        """
        if self.port_name is None:
            return False
        with self.lock:
            on_sent = off_sent = False
            try:
                on_sent = self._send(self.on_bytes)
                if on_sent:
                    time.sleep(dur_ms / 1000)
            finally:
                # always try to turn it off, even if turning it on failed
                off_sent = self._send(self.off_bytes)
                self._disconnect()
        if not (on_sent and off_sent):
            self._report_not_responding()
        return on_sent and off_sent

    def produceSmokeAsync(self, dur_ms : int = 1000):
        """Run produceSmoke in a background thread so the caller isn't blocked.

        Ignored if smoke is already being produced.
        """
        if self.smoke_thread is not None and self.smoke_thread.is_alive():
            return
        self.smoke_thread = threading.Thread(target=self.produceSmoke, args=(dur_ms,), daemon=True)
        self.smoke_thread.start()


def find_ch340_device() -> str:
    """
    Finds and prints information about connected CH340 devices.
    """
    ch340_ports = []
    ports = serial.tools.list_ports.comports()
    #print(ports)
    if ports is None:
        print('No comports found')
        return None

    for port in ports:
        print(port.description)
        # CH340 devices often have "CH340" in their description or manufacturer string.
        # You might need to adjust this check based on your specific device.
        if (port.vid, port.pid) == (CH340_VID, CH340_PID) or "USB Serial" in port.description:
            print(f"  Port: {port.device}")
            print(f"  Description: {port.description}")
            print(f"  Manufacturer: {port.manufacturer}")
            print(f"  Hardware ID: {port.hwid}\n")
            return port.device

    return None

if __name__ == "__main__":
    port_name = find_ch340_device()
    if port_name is not None:
        fg = FogMachine(port_name)
        print("ok" if fg.produceSmoke(500) else "failed")