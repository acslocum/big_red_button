import configparser

import pygame
# from gpiozero import OutputDevice

from video_queue import VideoQueue

CONFIG_FILE = "config.ini"
CONFIG_SOUND_PATH = "sound_folder"
CONFIG_DEBUG = "debug"
CONFIG_OUTPUT_PIN = "output_pin"
CONFIG_PINS_ENABLED = "pins_enabled"


class BigRedButton:
    """Waits for the button, then plays a random mp3 with the output pin held HIGH."""

    def __init__(self, config_file=CONFIG_FILE):
        config = configparser.ConfigParser(allow_unnamed_section=True)
        config.read(config_file)
        settings = config[configparser.UNNAMED_SECTION]
        self.debug_enabled = settings.getboolean(CONFIG_DEBUG, fallback=False)
        self.sounds = VideoQueue(settings[CONFIG_SOUND_PATH], pattern="*.mp3")
        self.pins_enabled = settings[CONFIG_PINS_ENABLED]
        if self.pins_enabled:
            self.output_pin = OutputDevice(settings.getint(CONFIG_OUTPUT_PIN, fallback=17), initial_value=False)
        self.quit_requested = False

    def debug(self, value):
        if self.debug_enabled:
            print(value)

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
        """Wait until a key is pressed. Returns False if the window was closed instead."""
        while not self.quit_requested:
            if self.read_events():
                return True
            pygame.time.wait(16)
        return False

    def play_sound(self, path):
        """Play one mp3 to the end with the output pin HIGH. Key presses meanwhile are ignored."""
        self.debug(path)
        pygame.mixer.music.load(path)
        pygame.mixer.music.play()
        if self.pins_enabled:
            self.output_pin.on()
        while pygame.mixer.music.get_busy() and not self.quit_requested:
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
        # a window is still needed: pygame only receives key presses through one
        win = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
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
