#!/bin/bash
# Runs a local MQTT broker (Mosquitto) on localhost:1883 in this terminal.
# Stop it with Ctrl+C. Each connection and message is printed as it happens.
#
# Install Mosquitto first:  brew install mosquitto
#
# button.py and send_number.py connect to it with mqtt_host = localhost in config.ini.

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

MOSQUITTO="$(command -v mosquitto)"
for candidate in /opt/homebrew/sbin/mosquitto /usr/local/sbin/mosquitto; do
    [ -z "$MOSQUITTO" ] && [ -x "$candidate" ] && MOSQUITTO="$candidate"
done
if [ -z "$MOSQUITTO" ]; then
    echo "mosquitto not found. Install it with: brew install mosquitto"
    exit 1
fi

exec "$MOSQUITTO" -c "$DIR/mosquitto.conf" -v
