import configparser
import threading

import pygame
from gpiozero import Button, OutputDevice

from video_queue import VideoQueue

CONFIG_FILE = "config.ini"
CONFIG_SOUND_PATH = "sound_folder"
CONFIG_DEBUG = "debug"
CONFIG_OUTPUT_PIN = "output_pin"
CONFIG_BUTTON_PIN = "button_pin"
CONFIG_PINS_ENABLED = "pins_enabled"
CONFIG_OUTPUT_STOP_SECONDS = "output_stop_seconds"


class BigRedButton:
    """Waits for the button, then plays a random mp3 with the output pin held HIGH."""

    def __init__(self, config_file=CONFIG_FILE):
        config = configparser.ConfigParser(allow_unnamed_section=True)
        config.read(config_file)
        settings = config[configparser.UNNAMED_SECTION]
        self.debug_enabled = settings.getboolean(CONFIG_DEBUG, fallback=False)
        self.sounds = VideoQueue(settings[CONFIG_SOUND_PATH], pattern="*.mp3")
        self.pins_enabled = settings.getboolean(CONFIG_PINS_ENABLED, fallback=True)
        # the output pin turns off this many seconds before the end of each sound
        self.output_stop_seconds = settings.getfloat(CONFIG_OUTPUT_STOP_SECONDS, fallback=10)
        # set from gpiozero's thread when the GPIO button is pressed
        self.gpio_pressed = threading.Event()
        if self.pins_enabled:
            self.output_pin = OutputDevice(settings.getint(CONFIG_OUTPUT_PIN, fallback=17), initial_value=False)
            # button wired between the pin and ground; gpiozero turns on the internal pull-up
            self.button = Button(settings.getint(CONFIG_BUTTON_PIN), bounce_time=0.05)
            self.button.when_pressed = self.gpio_pressed.set
        self.quit_requested = False

    def debug(self, value):
        if self.debug_enabled:
            print(value, flush=True)

    def read_events(self):
        """Read pending events; returns True if the button (any key) was pressed."""
        pressed = False
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.quit_requested = True
            elif event.type == pygame.KEYDOWN:
                pressed = True
        return pressed

    def wait_for_button(self):
        """Wait for the GPIO button or a key press. Returns False if the window was closed instead."""
        # ignore GPIO presses that happened while the last sound was playing
        self.gpio_pressed.clear()
        while not self.quit_requested:
            if self.read_events() or self.gpio_pressed.is_set():
                return True
            pygame.time.wait(16)
        return False

    def play_sound(self, path):
        """Play one mp3 to the end. Key presses meanwhile are ignored.

        The output pin is HIGH until output_stop_seconds before the end, then LOW.
        """
        self.debug(path)
        length = pygame.mixer.Sound(path).get_length()  # seconds
        pygame.mixer.music.load(path)
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy() and not self.quit_requested:
            remaining = length - pygame.mixer.music.get_pos() / 1000
            if self.pins_enabled:
                if remaining > self.output_stop_seconds:
                    self.output_pin.on()
                else:
                    self.output_pin.off()
            self.read_events()
            pygame.time.wait(16)
            # self.debug("in loop")
        pygame.mixer.music.stop()
        self.debug("done")
        if self.pins_enabled:
            self.output_pin.off()

    def step(self):
        if self.wait_for_button():
            self.play_sound(self.sounds.next())

    def run(self):
        pygame.init()
        # small window, only needed for key presses (e.g. over VNC or on a mac):
        # click it, then press any key. The GPIO button works without it.
        pygame.display.set_caption("big red button")
        win = pygame.display.set_mode((320, 240))
        win.fill((0, 0, 0))
        pygame.display.update()
        try:
            while not self.quit_requested:
                self.step()
        finally:
            if self.pins_enabled:
                self.output_pin.off()
            pygame.quit()


if __name__ == "__main__":
    BigRedButton().run()
