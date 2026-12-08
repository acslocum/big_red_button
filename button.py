import configparser

import pygame
from pyvidplayer2 import Video

from video_queue import VideoQueue

CONFIG_FILE = "config.ini"
CONFIG_VIDEO_PATH = "video_folder"
CONFIG_IDLE_VIDEO_PATH = "idle_video_folder"
CONFIG_DEBUG = "debug"


class BigRedButton:
    """Loops idle videos until the button is pushed, then plays a button video."""

    def __init__(self, config_file=CONFIG_FILE):
        config = configparser.ConfigParser(allow_unnamed_section=True)
        config.read(config_file)
        settings = config[configparser.UNNAMED_SECTION]
        self.debug_enabled = settings.getboolean(CONFIG_DEBUG, fallback=False)
        self.videos = VideoQueue(settings[CONFIG_VIDEO_PATH])
        self.idle_videos = VideoQueue(settings[CONFIG_IDLE_VIDEO_PATH])
        self.quit_requested = False
        self.button_pushed = False

    def debug(self, value):
        if self.debug_enabled:
            print(value)

    def play_video(self, path, interruptible):
        """Play one video. If interruptible, a key press stops it and counts as a button push."""
        self.debug(path)
        vid = Video(path)
        win = pygame.display.set_mode(vid.current_size, pygame.FULLSCREEN | pygame.SCALED)
        while vid.active:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    vid.stop()
                    self.quit_requested = True
                elif event.type == pygame.KEYDOWN and interruptible:
                    vid.stop()
                    self.button_pushed = True
            if vid.draw(win, (0, 0), force_draw=False):
                pygame.display.update()
            pygame.time.wait(16)  # around 60 fps
        vid.close()

    def step(self):
        self.play_video(self.idle_videos.next(), interruptible=True)
        if self.button_pushed and not self.quit_requested:
            self.button_pushed = False
            self.play_video(self.videos.next(), interruptible=False)

    def run(self):
        pygame.init()
        try:
            while not self.quit_requested:
                self.step()
        finally:
            pygame.quit()


if __name__ == "__main__":
    BigRedButton().run()
