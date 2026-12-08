import glob
import os
import random


class VideoQueue:
    """A directory of videos played in a random order.

    Every video in the directory plays once before any repeats. When the
    queue runs out it is reshuffled, avoiding playing the same video twice
    in a row across the reshuffle.
    """

    def __init__(self, directory, pattern="*.mp4"):
        self.directory = directory
        self.pattern = pattern
        self.queue = []
        self.last_played = None

    def _load(self):
        videos = glob.glob(os.path.join(self.directory, self.pattern))
        if not videos:
            raise FileNotFoundError(f"no videos matching {self.pattern} in {self.directory}")
        random.shuffle(videos)
        if len(videos) > 1 and videos[0] == self.last_played:
            videos.append(videos.pop(0))
        return videos

    def next(self):
        if not self.queue:
            self.queue = self._load()
        self.last_played = self.queue.pop(0)
        return self.last_played
