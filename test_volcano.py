"""Tests for the volcano branch: video queues, MQTT number handling, and the fog machine.

Run from this directory with:  python3 -m unittest -v test_volcano

pygame, pyvidplayer2, paho-mqtt and pyserial are replaced with stand-ins, so the
tests need no display, broker, fog machine or installed packages. They build
their own temporary video folders and config file instead of using videos/.
"""
import contextlib
import io
import os
import sys
import tempfile
import time
import types
import unittest


# --- stand-ins for external libraries (installed before importing our modules) ---

class FakeVideo:
    """Plays for FRAMES frames, one second each. `script` maps (folder, frame) -> numbers to send over MQTT then."""

    FRAMES = 10
    script = {}
    log = []
    app = None

    def __init__(self, path):
        self.kind = os.path.basename(os.path.dirname(path))
        self.frame = 0
        self.active = True
        self.stopped = False
        self.current_size = (1, 1)
        self.duration = float(FakeVideo.FRAMES)
        FakeVideo.current = self

    def get_pos(self):
        return float(self.frame)

    def draw(self, *args, **kwargs):
        for number in FakeVideo.script.get((self.kind, self.frame), []):
            FakeVideo.app.incoming.put(number)
        self.frame += 1
        if self.frame >= FakeVideo.FRAMES:
            self.active = False
        return False

    def stop(self):
        self.active = False
        self.stopped = True

    def close(self):
        FakeVideo.log.append((self.kind, "cut" if self.stopped else "full"))


class FakeMqttClient:
    """Records (topic, payload, retain) for every publish."""

    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, payload, retain))

    def subscribe(self, topic):
        self.subscribed = topic


class FakeSerial:
    """Records relay commands and connections ("open"/"close" appear in `log` alongside writes).

    Set fail=True to make every write raise, or fail_writes=n to make only the next n writes raise.
    """

    writes = []
    log = []
    fail = False
    fail_writes = 0

    @classmethod
    def reset(cls):
        cls.writes = []
        cls.log = []
        cls.fail = False
        cls.fail_writes = 0

    def __init__(self, port, baud):
        self.is_open = True
        FakeSerial.log.append("open")

    def close(self):
        self.is_open = False
        FakeSerial.log.append("close")

    def flush(self):
        pass

    def write(self, data):
        if FakeSerial.fail or FakeSerial.fail_writes > 0:
            FakeSerial.fail_writes = max(0, FakeSerial.fail_writes - 1)
            FakeSerial.writes.append("FAILED")
            FakeSerial.log.append("FAILED")
            raise OSError(22, "Invalid argument")
        command = "ON" if data == b"\xa0\x01\x01\xa2" else "OFF"
        FakeSerial.writes.append(command)
        FakeSerial.log.append(command)
        return 4


def install_stand_ins():
    pygame = types.ModuleType("pygame")
    pygame.QUIT = 256
    pygame.KEYDOWN = 768
    pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_TAB = 13, 1073741912, 9
    pygame.FULLSCREEN = pygame.SCALED = 0
    pygame.display = types.SimpleNamespace(set_mode=lambda *a: None, update=lambda: None)
    pygame.event = types.SimpleNamespace(get=lambda: [])
    pygame.time = types.SimpleNamespace(wait=lambda ms: None)
    pygame.init = pygame.quit = lambda: None
    sys.modules["pygame"] = pygame

    sys.modules["pyvidplayer2"] = types.SimpleNamespace(Video=FakeVideo)

    client = types.ModuleType("paho.mqtt.client")
    client.Client = None
    client.CallbackAPIVersion = types.SimpleNamespace(VERSION2=2)
    sys.modules["paho"] = types.ModuleType("paho")
    sys.modules["paho.mqtt"] = types.ModuleType("paho.mqtt")
    sys.modules["paho.mqtt.client"] = client

    list_ports = types.ModuleType("serial.tools.list_ports")
    list_ports.comports = lambda: []
    serial = types.ModuleType("serial")
    serial.Serial = FakeSerial
    serial.tools = types.ModuleType("serial.tools")
    serial.tools.list_ports = list_ports
    sys.modules["serial"] = serial
    sys.modules["serial.tools"] = serial.tools
    sys.modules["serial.tools.list_ports"] = list_ports


install_stand_ins()

import button  # noqa: E402
import fog_machine  # noqa: E402
from video_queue import VideoQueue  # noqa: E402


def make_video_folders(root, names=("idle", "good", "recycled", "bad"), per_folder=2):
    for name in names:
        os.makedirs(os.path.join(root, name))
        for i in range(per_folder):
            open(os.path.join(root, name, f"{name}{i}.mp4"), "w").close()


def write_config(root, **overrides):
    settings = {
        "idle_video_folder": os.path.join(root, "idle"),
        "good_video_folder": os.path.join(root, "good"),
        "recycled_video_folder": os.path.join(root, "recycled"),
        "bad_video_folder": os.path.join(root, "bad"),
        "mqtt_host": "localhost",
        "mqtt_topic": "test",
        "mqtt_enable_topic": "enable",
        "enable_seconds": "3",
        "fog_port": "",
        "fog_duration_ms": "100",
        "fog_attempts": "5",
        "seen_numbers_file": os.path.join(root, "seen_numbers.txt"),
        "debug": "False",
    }
    settings.update(overrides)
    path = os.path.join(root, "config.ini")
    with open(path, "w") as f:
        for key, value in settings.items():
            f.write(f"{key} = {value}\n")
    return path


class FakeReasonCode:
    def __init__(self, name, is_failure):
        self.name = name
        self.is_failure = is_failure

    def __str__(self):
        return self.name


SUCCESS = FakeReasonCode("Success", False)
NOT_AUTHORIZED = FakeReasonCode("Not authorized", True)


class FakeMessage:
    def __init__(self, payload):
        self.payload = payload


# --- tests ---

class VideoQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_plays_every_video_once_before_repeating(self):
        make_video_folders(self.root, names=("v",), per_folder=4)
        q = VideoQueue(os.path.join(self.root, "v"))
        first_round = [q.next() for _ in range(4)]
        second_round = [q.next() for _ in range(4)]
        self.assertEqual(len(set(first_round)), 4)
        self.assertEqual(set(first_round), set(second_round))

    def test_never_repeats_a_video_across_a_reshuffle(self):
        make_video_folders(self.root, names=("v",), per_folder=2)
        q = VideoQueue(os.path.join(self.root, "v"))
        played = [q.next() for _ in range(200)]
        for previous, current in zip(played, played[1:]):
            self.assertNotEqual(previous, current)

    def test_single_video_folder_repeats_that_video(self):
        make_video_folders(self.root, names=("v",), per_folder=1)
        q = VideoQueue(os.path.join(self.root, "v"))
        self.assertEqual(q.next(), q.next())

    def test_empty_folder_raises(self):
        os.makedirs(os.path.join(self.root, "empty"))
        with self.assertRaises(FileNotFoundError):
            VideoQueue(os.path.join(self.root, "empty")).next()


class VolcanoTestCase(unittest.TestCase):
    """Builds a Volcano with temporary folders and a fake fog machine on /dev/fake."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        make_video_folders(self.root)
        FakeVideo.script = {}
        FakeVideo.log = []
        FakeSerial.reset()
        self.original_find = button.find_ch340_device
        button.find_ch340_device = lambda: "/dev/fake"
        self.app = button.Volcano(write_config(self.root))
        FakeVideo.app = self.app

    def tearDown(self):
        # let background smoke finish so its relay writes don't land in a later test
        self.wait_for_fog()
        button.find_ch340_device = self.original_find
        self.tmp.cleanup()

    def step(self, script=None):
        """Run one idle + follow-up cycle and return [(folder, 'cut'|'full'), ...]."""
        FakeVideo.script = script or {}
        FakeVideo.log = []
        self.app.step()
        return FakeVideo.log

    def wait_for_fog(self):
        thread = self.app.fog_machine.smoke_thread
        if thread is not None:
            thread.join(timeout=5)


class SeenNumbersFileTests(VolcanoTestCase):
    def seen_file(self):
        return os.path.join(self.root, "seen_numbers.txt")

    def restart(self):
        self.app = button.Volcano(write_config(self.root))
        FakeVideo.app = self.app

    def test_starts_empty_without_a_file(self):
        self.assertFalse(os.path.exists(self.seen_file()))
        self.assertEqual(self.app.seen_numbers, set())

    def test_new_numbers_are_appended_to_the_file(self):
        self.step({("idle", 3): [5]})
        self.step({("idle", 3): [8]})
        with open(self.seen_file()) as f:
            self.assertEqual(f.read(), "5\n8\n")

    def test_repeats_are_not_written_again(self):
        self.step({("idle", 3): [5]})
        self.step({("idle", 3): [5]})
        with open(self.seen_file()) as f:
            self.assertEqual(f.read(), "5\n")

    def test_numbers_survive_a_restart(self):
        self.step({("idle", 3): [5]})
        self.restart()
        self.assertEqual(self.app.seen_numbers, {5})
        self.assertEqual(self.step({("idle", 3): [5]}), [("idle", "cut"), ("recycled", "full")])

    def test_deleting_the_file_resets(self):
        self.step({("idle", 3): [5]})
        os.remove(self.seen_file())
        self.restart()
        self.assertEqual(self.step({("idle", 3): [5]}), [("idle", "cut"), ("good", "full")])

    def test_blank_and_bad_lines_are_skipped(self):
        with open(self.seen_file(), "w") as f:
            f.write("5\n\n  7 \nabc\n")
        logged = []
        original_log = button.Volcano.log
        button.Volcano.log = lambda app, value: logged.append(value)
        try:
            self.restart()
        finally:
            button.Volcano.log = original_log
        self.assertEqual(self.app.seen_numbers, {5, 7})
        self.assertEqual(len(logged), 1)
        self.assertIn("'abc'", logged[0])

    def test_unwritable_file_is_reported_but_number_still_counts(self):
        self.app.seen_numbers_file = os.path.join(self.root, "missing-folder", "seen.txt")
        logged = []
        self.app.log = logged.append
        self.assertEqual(self.step({("idle", 3): [5]}), [("idle", "cut"), ("good", "full")])
        self.assertIn(5, self.app.seen_numbers)
        self.assertIn("could not save seen number 5", logged[0])


class ScannerTests(VolcanoTestCase):
    """The USB QR scanner's key handling."""

    def type_keys(self, text, end="\r"):
        keys = {"\r": 13, "\t": 9, "enter": 1073741912}
        for char in text:
            self.app.on_scanner_key(types.SimpleNamespace(key=ord(char), unicode=char))
        if end:
            self.app.on_scanner_key(types.SimpleNamespace(key=keys[end], unicode=end if end != "enter" else "\r"))

    def received(self):
        numbers = []
        while not self.app.incoming.empty():
            numbers.append(self.app.incoming.get_nowait())
        return numbers

    def test_three_digits_queue_a_number_without_enter(self):
        self.type_keys("105", end=None)
        self.assertEqual(self.received(), [105])

    def test_enter_after_a_code_is_harmless(self):
        self.type_keys("105")
        self.type_keys("106", end="enter")
        self.type_keys("107", end="\t")
        self.assertEqual(self.received(), [105, 106, 107])

    def test_leading_zeros_are_kept_as_the_same_number(self):
        self.type_keys("007")
        self.assertEqual(self.received(), [7])

    def test_any_three_digits_are_accepted(self):
        self.type_keys("000")
        self.type_keys("999")
        self.assertEqual(self.received(), [0, 999])

    def test_short_code_is_rejected(self):
        self.app.log = lambda value: None
        self.type_keys("42")
        self.assertEqual(self.received(), [])

    def test_nothing_queued_while_a_code_is_incomplete(self):
        self.type_keys("42", end=None)
        self.assertEqual(self.received(), [])

    def test_non_numeric_scan_is_ignored(self):
        self.app.log = lambda value: None
        self.type_keys("abc")
        self.type_keys("009")
        self.assertEqual(self.received(), [9])

    def test_empty_enter_is_ignored(self):
        self.type_keys("")
        self.assertEqual(self.received(), [])

    def test_short_scan_without_enter_is_rejected_after_a_pause(self):
        logged = []
        self.app.log = logged.append
        self.app.scanner_max_gap_seconds = 0.05
        self.type_keys("10", end=None)
        self.app.scanner_poll()
        self.assertEqual(logged, [])  # still typing, as far as we know
        time.sleep(0.1)
        self.app.scanner_poll()
        self.assertEqual(self.received(), [])
        self.assertIn("rejected '10'", logged[0])

    def test_slow_stray_key_is_dropped_before_a_scan(self):
        self.app.scanner_max_gap_seconds = 0.05
        self.app.log = lambda value: None
        self.type_keys("x", end=None)
        time.sleep(0.1)
        self.type_keys("055")
        self.assertEqual(self.received(), [55])

    def test_scanned_number_goes_through_the_normal_flow(self):
        # scan partway through the idle video, as a visitor would
        FakeVideo.script = {}
        original_draw = FakeVideo.draw

        def draw_and_scan(video, *args, **kwargs):
            if video.kind == "idle" and video.frame == 3:
                self.type_keys("005")
            return original_draw(video, *args, **kwargs)

        FakeVideo.draw = draw_and_scan
        self.addCleanup(setattr, FakeVideo, "draw", original_draw)
        FakeVideo.log = []
        self.app.step()
        self.assertEqual(FakeVideo.log, [("idle", "cut"), ("good", "full")])
        self.assertEqual(self.app.seen_numbers, {5})


class MqttMessageTests(VolcanoTestCase):
    def received(self):
        numbers = []
        while not self.app.incoming.empty():
            numbers.append(self.app.incoming.get_nowait())
        return numbers

    def test_integer_payloads_are_queued(self):
        for payload in (b"5", b" 7\n", b"-3"):
            self.app.on_message(None, None, FakeMessage(payload))
        self.assertEqual(self.received(), [5, 7, -3])

    def test_non_integer_payloads_are_ignored(self):
        for payload in (b"abc", b"", b"4.5", b"\xff"):
            self.app.on_message(None, None, FakeMessage(payload))
        self.assertEqual(self.received(), [])


class PlaybackTests(VolcanoTestCase):
    def test_new_number_interrupts_idle_and_plays_good(self):
        self.assertEqual(self.step({("idle", 3): [5]}), [("idle", "cut"), ("good", "full")])

    def test_repeated_number_interrupts_idle_and_plays_recycled(self):
        self.step({("idle", 3): [5]})
        self.assertEqual(self.step({("idle", 3): [5]}), [("idle", "cut"), ("recycled", "full")])

    def test_no_number_plays_whole_idle_then_bad(self):
        self.assertEqual(self.step(), [("idle", "full"), ("bad", "full")])

    def test_only_first_number_of_a_burst_counts(self):
        self.assertEqual(self.step({("idle", 2): [8, 9]}), [("idle", "cut"), ("good", "full")])
        self.assertEqual(self.app.seen_numbers, {8})
        self.assertTrue(self.app.incoming.empty())

    def test_numbers_during_follow_up_videos_are_ignored(self):
        during_follow_up = {(kind, 4): [6] for kind in ("good", "recycled", "bad")}
        self.step(during_follow_up)
        self.assertEqual(self.step(), [("idle", "full"), ("bad", "full")])
        self.assertNotIn(6, self.app.seen_numbers)

    def test_numbers_queued_before_idle_starts_are_ignored(self):
        self.app.incoming.put(5)
        self.assertEqual(self.step(), [("idle", "full"), ("bad", "full")])
        self.assertEqual(self.app.seen_numbers, set())


class ScannerPlaybackTests(VolcanoTestCase):
    """Scans arrive as KEYDOWN events in play_video's event loop."""

    def setUp(self):
        super().setUp()
        self.scans = {}  # (folder, frame) -> text the scanner types then
        self.original_get = button.pygame.event.get
        button.pygame.event.get = self.events

    def tearDown(self):
        button.pygame.event.get = self.original_get
        super().tearDown()

    def events(self):
        video = FakeVideo.current
        text = self.scans.pop((video.kind, video.frame), None)
        if text is None:
            return []
        keys = [types.SimpleNamespace(type=button.pygame.KEYDOWN, key=ord(c), unicode=c) for c in text]
        if self.send_enter:
            keys.append(types.SimpleNamespace(type=button.pygame.KEYDOWN, key=13, unicode="\r"))
        return keys

    send_enter = True

    def test_scan_without_enter_interrupts_idle(self):
        # this scanner sends no Enter
        self.send_enter = False
        self.scans = {("idle", 3): "105"}
        self.assertEqual(self.step(), [("idle", "cut"), ("good", "full")])
        self.assertEqual(self.app.seen_numbers, {105})

    def test_scan_interrupts_idle_and_plays_good(self):
        self.scans = {("idle", 3): "042"}
        self.assertEqual(self.step(), [("idle", "cut"), ("good", "full")])
        self.assertEqual(self.app.seen_numbers, {42})

    def test_repeated_scan_plays_recycled(self):
        self.scans = {("idle", 3): "042"}
        self.step()
        self.scans = {("idle", 5): "042"}
        self.assertEqual(self.step(), [("idle", "cut"), ("recycled", "full")])

    def test_scan_during_follow_up_is_ignored(self):
        self.scans = {("bad", 4): "042"}
        self.assertEqual(self.step(), [("idle", "full"), ("bad", "full")])
        self.assertEqual(self.step(), [("idle", "full"), ("bad", "full")])
        self.assertEqual(self.app.seen_numbers, set())


class EnableTopicTests(VolcanoTestCase):
    """Idle videos are 10 one-second frames; enable_seconds is 3 in the test config."""

    def setUp(self):
        super().setUp()
        self.client = FakeMqttClient()
        self.app.mqtt_client = self.client
        self.events = []
        original = self.client.publish

        def publish(topic, payload, qos=0, retain=False):
            frame = self.current_video.frame if self.current_video else None
            kind = self.current_video.kind if self.current_video else None
            self.events.append((payload, kind, frame))
            original(topic, payload, qos, retain)

        self.client.publish = publish
        self.current_video = None
        original_init = FakeVideo.__init__

        def tracking_init(video, path):
            original_init(video, path)
            self.current_video = video

        FakeVideo.__init__ = tracking_init
        self.addCleanup(setattr, FakeVideo, "__init__", original_init)

    def test_enable_sent_in_last_seconds_and_disable_at_end_of_idle(self):
        self.step()
        # "1" with 3 seconds left (frame 7 of 10), "0" once the idle video closed
        self.assertEqual(self.events, [("1", "idle", 7), ("0", "idle", 10)])

    def test_published_to_enable_topic_and_retained(self):
        self.step()
        self.assertEqual(self.client.published, [("enable", "1", True), ("enable", "0", True)])

    def test_disable_sent_when_a_number_cuts_the_idle_short(self):
        self.step({("idle", 8): [5]})
        self.assertEqual([payload for payload, _, _ in self.events], ["1", "0"])
        self.assertEqual(self.events[1][1], "idle")

    def test_nothing_sent_if_number_arrives_before_the_last_seconds(self):
        self.step({("idle", 2): [5]})
        self.assertEqual(self.events, [])

    def test_follow_up_videos_do_not_send_enable(self):
        self.step()
        self.assertEqual([kind for _, kind, _ in self.events], ["idle", "idle"])

    def test_short_idle_video_enables_immediately(self):
        self.app.enable_seconds = 60
        self.step()
        self.assertEqual(self.events, [("1", "idle", 0), ("0", "idle", 10)])

    def test_connect_sends_current_state(self):
        self.app.on_connect(self.client, None, None, SUCCESS, None)
        self.assertEqual(self.client.published[0], ("enable", "0", True))
        self.app.enabled = True
        self.app.on_connect(self.client, None, None, SUCCESS, None)
        self.assertEqual(self.client.published[-1], ("enable", "1", True))

    def test_enable_seconds_comes_from_config(self):
        self.assertEqual(self.app.enable_seconds, 3)


class MqttConnectionReportTests(VolcanoTestCase):
    def setUp(self):
        super().setUp()
        self.client = FakeMqttClient()
        self.app.mqtt_client = self.client
        self.logged = []
        self.app.log = self.logged.append

    def test_refused_login_is_reported_and_nothing_is_sent(self):
        self.app.on_connect(self.client, None, None, NOT_AUTHORIZED, None)
        self.assertEqual(len(self.logged), 1)
        self.assertIn("refused the connection: Not authorized", self.logged[0])
        self.assertIn("localhost:1883", self.logged[0])
        self.assertEqual(self.client.published, [])
        self.assertFalse(hasattr(self.client, "subscribed"))

    def test_successful_connect_is_reported_and_does_not_subscribe(self):
        # numbers come from the USB scanner now, not mqtt_topic
        self.app.on_connect(self.client, None, None, SUCCESS, None)
        self.assertEqual(self.logged, ["MQTT: connected to localhost:1883"])
        self.assertFalse(hasattr(self.client, "subscribed"))

    def test_unreachable_broker_is_reported(self):
        self.app.on_connect_fail(self.client, None)
        self.assertIn("could not reach localhost:1883", self.logged[0])

    def test_refused_subscription_is_reported(self):
        self.app.on_subscribe(self.client, None, 1, [NOT_AUTHORIZED], None)
        self.assertIn("subscribing to 'test' was refused: Not authorized", self.logged[0])

    def test_successful_subscription_is_quiet(self):
        self.app.on_subscribe(self.client, None, 1, [SUCCESS], None)
        self.assertEqual(self.logged, [])

    def test_lost_connection_is_reported_once(self):
        self.app.on_connect(self.client, None, None, SUCCESS, None)
        self.logged.clear()
        self.app.on_disconnect(self.client, None, None, FakeReasonCode("Unspecified error", True), None)
        self.app.on_disconnect(self.client, None, None, FakeReasonCode("Unspecified error", True), None)
        self.assertEqual(len(self.logged), 1)
        self.assertIn("disconnected from localhost:1883", self.logged[0])

    def test_login_is_read_from_secrets_ini(self):
        with open(os.path.join(self.root, "secrets.ini"), "w") as f:
            f.write("mqtt_username = from-secrets\nmqtt_password = pw\n")
        app = button.Volcano(write_config(self.root))
        self.assertEqual(app.settings["mqtt_username"], "from-secrets")
        self.assertEqual(app.settings["mqtt_password"], "pw")

    def test_works_without_secrets_ini(self):
        self.assertEqual(self.app.settings.get("mqtt_username", fallback=""), "")

    def test_password_is_never_logged(self):
        app = button.Volcano(write_config(self.root, mqtt_username="user", mqtt_password="s3cret-pw"))
        logged = []
        app.log = logged.append
        app.mqtt_client = self.client
        app.on_connect(self.client, None, None, NOT_AUTHORIZED, None)
        app.on_connect_fail(self.client, None)
        self.assertTrue(logged)
        self.assertFalse(any("s3cret-pw" in line for line in logged))


class FogTests(VolcanoTestCase):
    def test_bad_video_runs_fog(self):
        self.step()
        self.wait_for_fog()
        self.assertEqual(FakeSerial.writes, ["ON", "OFF"])

    def test_recycled_video_runs_fog(self):
        self.step({("idle", 3): [5]})
        self.wait_for_fog()
        FakeSerial.reset()
        self.step({("idle", 3): [5]})
        self.wait_for_fog()
        self.assertEqual(FakeSerial.writes, ["ON", "OFF"])

    def test_good_video_does_not_run_fog(self):
        self.step({("idle", 3): [5]})
        self.wait_for_fog()
        self.assertEqual(FakeSerial.writes, [])

    def test_fog_does_not_block_the_video(self):
        self.app.fog_duration_ms = 1000
        started = time.monotonic()
        self.step()
        self.assertLess(time.monotonic() - started, 0.5)
        self.wait_for_fog()
        self.assertEqual(FakeSerial.writes, ["ON", "OFF"])

    def test_fog_duration_comes_from_config(self):
        self.assertEqual(self.app.fog_duration_ms, 100)

    def test_fog_attempts_comes_from_config(self):
        app = button.Volcano(write_config(self.root, fog_attempts="3"))
        self.assertEqual(app.fog_machine.attempts, 3)

    def test_fog_port_in_config_skips_detection(self):
        button.find_ch340_device = lambda: self.fail("should not search for the device")
        app = button.Volcano(write_config(self.root, fog_port="/dev/configured"))
        self.assertEqual(app.fog_machine.port_name, "/dev/configured")

    def test_missing_fog_machine_still_plays_videos(self):
        button.find_ch340_device = lambda: None
        app = button.Volcano(write_config(self.root))
        FakeVideo.app = app
        self.assertIsNone(app.fog_machine)
        FakeVideo.log = []
        app.step()
        self.assertEqual(FakeVideo.log, [("idle", "full"), ("bad", "full")])


class FogMachineTests(unittest.TestCase):
    def setUp(self):
        FakeSerial.reset()

    def test_port_is_not_opened_until_used(self):
        fog_machine.FogMachine("/dev/fake")
        self.assertEqual(FakeSerial.log, [])

    def test_smoke_run_uses_one_connection(self):
        fog_machine.FogMachine("/dev/fake").produceSmoke(10)
        self.assertEqual(FakeSerial.log, ["open", "ON", "OFF", "close"])

    def test_every_smoke_run_gets_a_fresh_connection(self):
        fog = fog_machine.FogMachine("/dev/fake")
        for _ in range(10):
            fog.produceSmoke(1)
        self.assertEqual(FakeSerial.log, ["open", "ON", "OFF", "close"] * 10)

    def test_failed_write_reconnects_and_retries(self):
        FakeSerial.fail_writes = 1
        fog_machine.FogMachine("/dev/fake").produceSmoke(10)
        self.assertEqual(FakeSerial.log, ["open", "FAILED", "close", "open", "ON", "OFF", "close"])

    def test_off_is_still_sent_when_on_fails(self):
        FakeSerial.fail_writes = 5
        fog_machine.FogMachine("/dev/fake", attempts=5).produceSmoke(10)
        self.assertEqual(FakeSerial.writes, ["FAILED"] * 5 + ["OFF"])
        self.assertEqual(FakeSerial.log[-1], "close")

    def test_smoke_reports_success(self):
        self.assertTrue(fog_machine.FogMachine("/dev/fake").produceSmoke(1))

    def test_failure_is_reported_in_three_lines_not_one_per_attempt(self):
        FakeSerial.fail = True
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = fog_machine.FogMachine("/dev/fake", attempts=5).produceSmoke(1)
        self.assertFalse(result)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 3)  # "on" failed, "off" failed, not responding
        self.assertIn('"on" failed after 5 attempts', lines[0])
        self.assertIn('"off" failed after 5 attempts', lines[1])
        self.assertIn("Unplug and replug its USB cable", lines[2])

    def test_failed_on_skips_the_wait(self):
        FakeSerial.fail_writes = 5
        started = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()):
            fog_machine.FogMachine("/dev/fake", attempts=5).produceSmoke(2000)
        self.assertLess(time.monotonic() - started, 1.5)

    def test_single_command_opens_and_closes(self):
        fog_machine.FogMachine("/dev/fake").closeRelay(False)
        self.assertEqual(FakeSerial.log, ["open", "OFF", "close"])

    def test_command_sent_once_when_it_succeeds(self):
        fog_machine.FogMachine("/dev/fake").closeRelay(True)
        self.assertEqual(FakeSerial.writes, ["ON"])

    def test_on_gives_up_after_configured_attempts(self):
        FakeSerial.fail = True
        fog_machine.FogMachine("/dev/fake", attempts=5).closeRelay(True)
        self.assertEqual(FakeSerial.writes, ["FAILED"] * 5)

    def test_off_gives_up_after_configured_attempts(self):
        FakeSerial.fail = True
        fog_machine.FogMachine("/dev/fake", attempts=5).closeRelay(False)
        self.assertEqual(FakeSerial.writes, ["FAILED"] * 5)

    def test_default_attempts_is_five(self):
        self.assertEqual(fog_machine.FogMachine("/dev/fake").attempts, 5)

    def test_async_smoke_is_ignored_while_already_smoking(self):
        fog = fog_machine.FogMachine("/dev/fake")
        fog.produceSmokeAsync(200)
        fog.produceSmokeAsync(200)
        fog.smoke_thread.join(timeout=5)
        self.assertEqual(FakeSerial.writes, ["ON", "OFF"])


class FindCh340Tests(unittest.TestCase):
    def find_with(self, *ports):
        sys.modules["serial.tools.list_ports"].comports = lambda: list(ports)
        return fog_machine.find_ch340_device()

    @staticmethod
    def port(device, description, vid=None, pid=None):
        return types.SimpleNamespace(device=device, description=description, vid=vid, pid=pid,
                                     manufacturer="", hwid="")

    def test_finds_by_usb_id(self):
        found = self.find_with(self.port("/dev/other", "Bluetooth"),
                               self.port("/dev/ttyUSB0", "something", 0x1A86, 0x7523))
        self.assertEqual(found, "/dev/ttyUSB0")

    def test_finds_by_description(self):
        self.assertEqual(self.find_with(self.port("/dev/ttyUSB1", "USB Serial")), "/dev/ttyUSB1")

    def test_returns_none_when_absent(self):
        self.assertIsNone(self.find_with(self.port("/dev/other", "Bluetooth")))


if __name__ == "__main__":
    unittest.main()
