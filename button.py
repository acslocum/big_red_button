import configparser
import queue

import paho.mqtt.client as mqtt
import pygame
from pyvidplayer2 import Video

from video_queue import VideoQueue

CONFIG_FILE = "config.ini"
CONFIG_IDLE_VIDEO_PATH = "idle_video_folder"
CONFIG_GOOD_VIDEO_PATH = "good_video_folder"
CONFIG_BAD_VIDEO_PATH = "bad_video_folder"
CONFIG_MQTT_HOST = "mqtt_host"
CONFIG_MQTT_PORT = "mqtt_port"
CONFIG_MQTT_TOPIC = "mqtt_topic"
CONFIG_MQTT_USERNAME = "mqtt_username"
CONFIG_MQTT_PASSWORD = "mqtt_password"
CONFIG_MQTT_TLS = "mqtt_tls"
CONFIG_DEBUG = "debug"


class Volcano:
    """Loops idle videos until an integer arrives over MQTT.

    A number never seen before plays a "good" video; a repeat plays a "bad" one.
    """

    def __init__(self, config_file=CONFIG_FILE):
        config = configparser.ConfigParser(allow_unnamed_section=True)
        config.read(config_file)
        self.settings = config[configparser.UNNAMED_SECTION]
        self.debug_enabled = self.settings.getboolean(CONFIG_DEBUG, fallback=False)
        self.idle_videos = VideoQueue(self.settings[CONFIG_IDLE_VIDEO_PATH])
        self.good_videos = VideoQueue(self.settings[CONFIG_GOOD_VIDEO_PATH])
        self.bad_videos = VideoQueue(self.settings[CONFIG_BAD_VIDEO_PATH])
        self.seen_numbers = set()
        # integers received from MQTT, filled by the MQTT network thread
        self.incoming = queue.Queue()
        self.quit_requested = False
        self.mqtt_client = None

    def debug(self, value):
        if self.debug_enabled:
            print(value)

    # --- MQTT -------------------------------------------------------------

    def start_mqtt(self):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        username = self.settings.get(CONFIG_MQTT_USERNAME, fallback="")
        if username:
            client.username_pw_set(username, self.settings.get(CONFIG_MQTT_PASSWORD, fallback=""))
        if self.settings.getboolean(CONFIG_MQTT_TLS, fallback=False):
            client.tls_set()
        client.on_connect = self.on_connect
        client.on_message = self.on_message
        # connect_async + loop_start: connects in the background and reconnects
        # automatically, so a missing network doesn't stop the idle videos
        client.connect_async(self.settings[CONFIG_MQTT_HOST], self.settings.getint(CONFIG_MQTT_PORT, fallback=1883))
        client.loop_start()
        self.mqtt_client = client

    def stop_mqtt(self):
        if self.mqtt_client is not None:
            self.mqtt_client.loop_stop()
            self.mqtt_client.disconnect()

    def on_connect(self, client, userdata, flags, reason_code, properties):
        self.debug(f"mqtt connected: {reason_code}")
        # subscribing here means we resubscribe after every reconnect
        client.subscribe(self.settings[CONFIG_MQTT_TOPIC])

    def on_message(self, client, userdata, message):
        payload = message.payload.decode("utf-8", errors="replace").strip()
        try:
            number = int(payload)
        except ValueError:
            self.debug(f"ignoring non-integer mqtt message: {payload!r}")
            return
        self.incoming.put(number)

    # --- playback ---------------------------------------------------------

    def play_video(self, path, interruptible):
        """Play one video. If interruptible, an incoming MQTT number stops it."""
        self.debug(path)
        vid = Video(path)
        win = pygame.display.set_mode(vid.current_size, pygame.FULLSCREEN | pygame.SCALED)
        while vid.active:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    vid.stop()
                    self.quit_requested = True
            if interruptible and not self.incoming.empty():
                vid.stop()
            if vid.draw(win, (0, 0), force_draw=False):
                pygame.display.update()
            pygame.time.wait(16)  # around 60 fps
        vid.close()

    def videos_for(self, number):
        if number in self.seen_numbers:
            self.debug(f"{number}: seen before, bad")
            return self.bad_videos
        self.seen_numbers.add(number)
        self.debug(f"{number}: new, good")
        return self.good_videos

    def step(self):
        if self.incoming.empty():
            self.play_video(self.idle_videos.next(), interruptible=True)
        if self.quit_requested:
            return
        try:
            number = self.incoming.get_nowait()
        except queue.Empty:
            return
        self.play_video(self.videos_for(number).next(), interruptible=False)

    def run(self):
        pygame.init()
        self.start_mqtt()
        try:
            while not self.quit_requested:
                self.step()
        finally:
            self.stop_mqtt()
            pygame.quit()


if __name__ == "__main__":
    Volcano().run()
