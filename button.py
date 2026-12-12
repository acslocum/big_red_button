import configparser
import os
import queue
import time

import paho.mqtt.client as mqtt
import pygame
from pyvidplayer2 import Video

from fog_machine import FogMachine, find_ch340_device
from video_queue import VideoQueue

CONFIG_FILE = "config.ini"
# broker login lives here so it stays out of git; read from the same folder as config.ini
SECRETS_FILE = "secrets.ini"
CONFIG_IDLE_VIDEO_PATH = "idle_video_folder"
CONFIG_GOOD_VIDEO_PATH = "good_video_folder"
CONFIG_RECYCLED_VIDEO_PATH = "recycled_video_folder"
CONFIG_BAD_VIDEO_PATH = "bad_video_folder"
CONFIG_MQTT_HOST = "mqtt_host"
CONFIG_MQTT_PORT = "mqtt_port"
CONFIG_MQTT_TOPIC = "mqtt_topic"
CONFIG_MQTT_ENABLE_TOPIC = "mqtt_enable_topic"
CONFIG_ENABLE_SECONDS = "enable_seconds"
CONFIG_MQTT_USERNAME = "mqtt_username"
CONFIG_MQTT_PASSWORD = "mqtt_password"
CONFIG_MQTT_TLS = "mqtt_tls"
CONFIG_FOG_PORT = "fog_port"
CONFIG_FOG_DURATION_MS = "fog_duration_ms"
CONFIG_FOG_ATTEMPTS = "fog_attempts"
CONFIG_SEEN_NUMBERS_FILE = "seen_numbers_file"
CONFIG_SCANNER_MAX_GAP_SECONDS = "scanner_max_gap_seconds"
CONFIG_SCANNER_CODE_LENGTH = "scanner_code_length"
CONFIG_DEBUG = "debug"


class Volcano:
    """Plays an idle video, then a follow-up video chosen by what MQTT sent meanwhile.

    A number arriving during the idle video stops it right away: a number never
    seen before plays a "good" video and a repeat plays a "recycled" one. If no
    number arrives by the end of the idle video, a "bad" video plays.
    Bad and recycled videos also run the fog machine.

    During the last enable_seconds of each idle video, "1" is published to the
    enable topic; "0" is published when the idle video ends.
    """

    def __init__(self, config_file=CONFIG_FILE):
        config = configparser.ConfigParser(allow_unnamed_section=True)
        config.read([config_file, os.path.join(os.path.dirname(config_file), SECRETS_FILE)])
        self.settings = config[configparser.UNNAMED_SECTION]
        self.debug_enabled = self.settings.getboolean(CONFIG_DEBUG, fallback=False)
        self.idle_videos = VideoQueue(self.settings[CONFIG_IDLE_VIDEO_PATH])
        self.good_videos = VideoQueue(self.settings[CONFIG_GOOD_VIDEO_PATH])
        self.recycled_videos = VideoQueue(self.settings[CONFIG_RECYCLED_VIDEO_PATH])
        self.bad_videos = VideoQueue(self.settings[CONFIG_BAD_VIDEO_PATH])
        # numbers already scanned, kept across restarts; delete the file to start over
        self.seen_numbers_file = self.settings.get(CONFIG_SEEN_NUMBERS_FILE, fallback="seen_numbers.txt")
        self.seen_numbers = self.load_seen_numbers()
        # scanned integers, filled from the USB QR scanner's key presses
        # (or by the MQTT network thread, if on_connect subscribes to mqtt_topic)
        self.incoming = queue.Queue()
        # USB QR scanner input (see "USB QR scanner" below)
        self.scanner_buffer = ""
        self.scanner_last_key_time = 0.0
        # a scanner types a whole code in a burst; a longer pause than this starts a new code
        self.scanner_max_gap_seconds = self.settings.getfloat(CONFIG_SCANNER_MAX_GAP_SECONDS, fallback=0.5)
        # every code is exactly this many digits, so a scan is complete as soon
        # as that many have arrived; anything else is rejected
        self.scanner_code_length = self.settings.getint(CONFIG_SCANNER_CODE_LENGTH, fallback=3)
        self.quit_requested = False
        self.mqtt_client = None
        self.mqtt_connected = False
        self.enable_seconds = self.settings.getfloat(CONFIG_ENABLE_SECONDS, fallback=60)
        self.enabled = False  # last value sent to the enable topic
        self.fog_duration_ms = self.settings.getint(CONFIG_FOG_DURATION_MS, fallback=3000)
        self.fog_machine = self.init_fog_machine()

    def debug(self, value):
        if self.debug_enabled:
            print(value, flush=True)

    def log(self, value):
        """Always printed, debug or not: for problems someone needs to see."""
        print(value, flush=True)

    # --- seen numbers -------------------------------------------------------

    def load_seen_numbers(self):
        """Read the seen numbers file (one integer per line). A missing file means none seen yet."""
        numbers = set()
        try:
            with open(self.seen_numbers_file) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        numbers.add(int(line))
                    except ValueError:
                        self.log(f"ignoring {line!r} in {self.seen_numbers_file}: not a number")
        except FileNotFoundError:
            pass
        self.debug(f"loaded {len(numbers)} seen numbers from {self.seen_numbers_file}")
        return numbers

    def remember_number(self, number):
        """Add a number to the set and append it to the file right away, so a crash doesn't lose it."""
        self.seen_numbers.add(number)
        try:
            with open(self.seen_numbers_file, "a") as f:
                f.write(f"{number}\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError as e:
            self.log(f"could not save seen number {number} to {self.seen_numbers_file}: {e}")

    # --- fog machine -------------------------------------------------------

    def init_fog_machine(self):
        """Find the CH340 relay once at startup; the port is reopened for every command."""
        port = self.settings.get(CONFIG_FOG_PORT, fallback="") or find_ch340_device()
        if not port:
            print("fog machine not found; continuing without fog")
            return None
        self.debug(f"fog machine on {port}")
        return FogMachine(port, self.settings.getint(CONFIG_FOG_ATTEMPTS, fallback=5))

    def start_fog(self):
        if self.fog_machine is not None:
            self.fog_machine.produceSmokeAsync(self.fog_duration_ms)

    def stop_fog(self):
        if self.fog_machine is not None:
            self.fog_machine.closeRelay(False)

    # --- MQTT -------------------------------------------------------------

    def start_mqtt(self):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        username = self.settings.get(CONFIG_MQTT_USERNAME, fallback="")
        if username:
            client.username_pw_set(username, self.settings.get(CONFIG_MQTT_PASSWORD, fallback=""))
        if self.settings.getboolean(CONFIG_MQTT_TLS, fallback=False):
            client.tls_set()
        client.on_connect = self.on_connect
        client.on_connect_fail = self.on_connect_fail
        client.on_disconnect = self.on_disconnect
        client.on_subscribe = self.on_subscribe
        client.on_message = self.on_message
        self.mqtt_client = client
        # connect_async + loop_start: connects in the background and reconnects
        # automatically, so a missing network doesn't stop the idle videos
        client.connect_async(self.settings[CONFIG_MQTT_HOST], self.settings.getint(CONFIG_MQTT_PORT, fallback=1883))
        client.loop_start()

    def stop_mqtt(self):
        if self.mqtt_client is not None:
            self.mqtt_client.loop_stop()
            self.mqtt_client.disconnect()

    def mqtt_address(self):
        return f"{self.settings[CONFIG_MQTT_HOST]}:{self.settings.getint(CONFIG_MQTT_PORT, fallback=1883)}"

    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            # e.g. "Not authorized" or "Bad user name or password"; paho keeps retrying
            self.log(f"MQTT: {self.mqtt_address()} refused the connection: {reason_code}. "
                     f"Check mqtt_username and mqtt_password in config.ini. Retrying.")
            return
        self.mqtt_connected = True
        self.log(f"MQTT: connected to {self.mqtt_address()}")
        # (re)send the current enable state: "0" at startup, "1" if we reconnect near the end of an idle video
        self.publish_enable(self.enabled)
        # Numbers now come from the USB QR scanner, so we don't subscribe.
        # To take numbers from MQTT again, uncomment this (subscribing here
        # means we resubscribe after every reconnect):
        # client.subscribe(self.settings[CONFIG_MQTT_TOPIC])

    def on_connect_fail(self, client, userdata):
        self.log(f"MQTT: could not reach {self.mqtt_address()}. Check mqtt_host and mqtt_port. Retrying.")

    def on_subscribe(self, client, userdata, mid, reason_code_list, properties):
        # the broker can accept the login but still refuse the topic (e.g. no permission)
        for reason_code in reason_code_list:
            if reason_code.is_failure:
                self.log(f"MQTT: subscribing to {self.settings[CONFIG_MQTT_TOPIC]!r} was refused: {reason_code}")

    def on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        # only report losing a working connection; failed attempts are reported above
        if self.mqtt_connected:
            self.mqtt_connected = False
            self.log(f"MQTT: disconnected from {self.mqtt_address()}: {reason_code}")

    def publish_enable(self, enabled):
        """Publish "1" (enabled) or "0" to the enable topic.

        Retained, so a client that connects later still gets the current value.
        """
        self.enabled = enabled
        if self.mqtt_client is None:
            return
        value = "1" if enabled else "0"
        self.debug(f"enable: {value}")
        self.mqtt_client.publish(self.settings[CONFIG_MQTT_ENABLE_TOPIC], value, qos=1, retain=True)

    def on_message(self, client, userdata, message):
        payload = message.payload.decode("utf-8", errors="replace").strip()
        try:
            number = int(payload)
        except ValueError:
            self.debug(f"ignoring non-integer mqtt message: {payload!r}")
            return
        self.incoming.put(number)

    # --- USB QR scanner ---------------------------------------------------
    #
    # A USB QR scanner shows up as a keyboard: scanning a code "types" its digits
    # and then usually presses Enter (a pause also ends a code, for scanners
    # that send no Enter). play_video's event loop passes every KEYDOWN to
    # on_scanner_key, which turns those key presses into numbers on
    # self.incoming, the same queue MQTT numbers used to go into, so the rest
    # of the program works unchanged. The enable "1"/"0" messages still go out
    # over MQTT.
    #
    # pygame only gets key presses while its window has focus, which the
    # fullscreen video window normally does.

    SCANNER_END_KEYS = ("K_RETURN", "K_KP_ENTER", "K_TAB")

    def on_scanner_key(self, event):
        """Handle one KEYDOWN from the scanner: collect characters until Enter (or Tab)."""
        # a scan that paused longer than the gap has already been submitted by scanner_poll
        self.scanner_poll()
        self.scanner_last_key_time = time.monotonic()
        if event.key in [getattr(pygame, name) for name in self.SCANNER_END_KEYS]:
            self.scanner_submit()
        elif event.unicode and event.unicode.isprintable():
            self.scanner_buffer += event.unicode
            if len(self.scanner_buffer) >= self.scanner_code_length:
                # a whole code: no need to wait for Enter or a pause
                self.scanner_submit()
        else:
            # shows what the scanner sends after a code, if it isn't Enter or Tab
            self.debug(f"scanner: ignoring key {event.key} {event.unicode!r}")

    def scanner_poll(self):
        """Submit the collected scan once no key has arrived for scanner_max_gap_seconds.

        Some scanners send no Enter after a code, so a pause also ends a scan.
        Called every frame from play_video.
        """
        if self.scanner_buffer and time.monotonic() - self.scanner_last_key_time > self.scanner_max_gap_seconds:
            self.scanner_submit()

    def scanner_submit(self):
        """Queue the collected scan as a number if it's a valid code; log and drop anything else."""
        text = self.scanner_buffer.strip()
        self.scanner_buffer = ""
        if not text:
            return
        if len(text) != self.scanner_code_length or not text.isdigit():
            self.log(f"scanner: rejected {text!r} (codes are {self.scanner_code_length} digits)")
            return
        self.queue_number_text(text, source="scanner")

    def queue_number_text(self, text, source):
        """Put text onto self.incoming if it's an integer; otherwise log and ignore it."""
        try:
            number = int(text)
        except ValueError:
            self.debug(f"ignoring non-integer {source} input: {text!r}")
            return False
        self.debug(f"{source}: {number}")
        self.incoming.put(number)
        return True

    # --- playback ---------------------------------------------------------

    def play_video(self, path, interruptible=False, enable_near_end=False):
        """Play one video to the end, or until the window is closed.

        If interruptible, an incoming scanned number also stops it.
        If enable_near_end, publish "1" to the enable topic once enable_seconds
        or less remain, and "0" when the video ends (however it ends).
        """
        self.debug(path)
        vid = Video(path)
        win = pygame.display.set_mode(vid.current_size, pygame.FULLSCREEN | pygame.SCALED)
        while vid.active:
            if enable_near_end and not self.enabled and vid.duration - vid.get_pos() <= self.enable_seconds:
                self.publish_enable(True)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    vid.stop()
                    self.quit_requested = True
                elif event.type == pygame.KEYDOWN:
                    self.on_scanner_key(event)
            self.scanner_poll()
            if interruptible and not self.incoming.empty():
                vid.stop()
            if vid.draw(win, (0, 0), force_draw=False):
                pygame.display.update()
            pygame.time.wait(16)  # around 60 fps
        vid.close()
        if enable_near_end and self.enabled:
            self.publish_enable(False)

    def discard_incoming(self):
        while True:
            try:
                self.debug(f"discarding number: {self.incoming.get_nowait()}")
            except queue.Empty:
                return

    def next_queue(self):
        """Pick the follow-up queue from the first waiting MQTT number, if any.

        Called once the idle video has ended, either at its end or because a
        number arrived. Any numbers after the first are discarded.
        """
        try:
            number = self.incoming.get_nowait()
        except queue.Empty:
            self.debug("no number: bad")
            return self.bad_videos
        self.discard_incoming()
        if number in self.seen_numbers:
            self.debug(f"{number}: seen before, recycled")
            return self.recycled_videos
        self.remember_number(number)
        self.debug(f"{number}: new, good")
        return self.good_videos

    def step(self):
        # only numbers that arrive during this idle video count
        self.discard_incoming()
        self.play_video(self.idle_videos.next(), interruptible=True, enable_near_end=True)
        if self.quit_requested:
            return
        videos = self.next_queue()
        if videos is self.bad_videos or videos is self.recycled_videos:
            self.start_fog()
        self.play_video(videos.next())

    def run(self):
        pygame.init()
        self.start_mqtt()
        try:
            while not self.quit_requested:
                self.step()
        finally:
            self.stop_fog()
            self.stop_mqtt()
            pygame.quit()


if __name__ == "__main__":
    Volcano().run()
