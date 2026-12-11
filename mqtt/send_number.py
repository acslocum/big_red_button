"""Send one number to the MQTT topic button.py listens to.

Usage (from the big_red_button folder or anywhere):
    python3 mqtt/send_number.py 42
    python3 mqtt/send_number.py 42 --host localhost --port 1883 --topic volcano/numbers

Host, port, topic and TLS default to the values in big_red_button/config.ini,
and the login to big_red_button/secrets.ini.
Needs paho-mqtt (pip install paho-mqtt).
"""
import argparse
import configparser
import os

import paho.mqtt.publish as publish

PROJECT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CONFIG_FILE = os.path.join(PROJECT_DIR, "config.ini")
SECRETS_FILE = os.path.join(PROJECT_DIR, "secrets.ini")


def main():
    config = configparser.ConfigParser(allow_unnamed_section=True)
    config.read([CONFIG_FILE, SECRETS_FILE])
    settings = config[configparser.UNNAMED_SECTION]

    parser = argparse.ArgumentParser(description="Send a number to the volcano MQTT topic.")
    parser.add_argument("number", type=int, help="the integer to send")
    parser.add_argument("--host", default=settings.get("mqtt_host", "localhost"))
    parser.add_argument("--port", type=int, default=settings.getint("mqtt_port", fallback=1883))
    parser.add_argument("--topic", default=settings.get("mqtt_topic", "volcano/numbers"))
    args = parser.parse_args()

    username = settings.get("mqtt_username", fallback="")
    auth = {"username": username, "password": settings.get("mqtt_password", fallback="")} if username else None
    tls = {} if settings.getboolean("mqtt_tls", fallback=False) else None

    publish.single(args.topic, str(args.number), hostname=args.host, port=args.port, auth=auth, tls=tls)
    print(f"sent {args.number} to {args.topic} on {args.host}:{args.port}")


if __name__ == "__main__":
    main()
