#!/bin/bash
# Launches button.py when the Raspberry Pi 5 desktop starts, and relaunches it if it exits.
#
# WHERE TO PUT IT
#   Leave this script in the big_red_button folder; don't copy it anywhere.
#   Make it executable once:
#       chmod +x /home/pi/big_red_button/start_button.sh
#   Then add this line to the end of ~/.config/labwc/autostart on the Pi
#   (create the file if it doesn't exist):
#       /home/pi/big_red_button/start_button.sh &
#   Change /home/pi/big_red_button to wherever the folder is on your Pi.
#
#   labwc is the desktop Raspberry Pi OS uses on a Pi 5. The Pi must also log
#   in to the desktop by itself:
#       sudo raspi-config  ->  System Options  ->  Boot / Auto Login  ->  Desktop Autologin
#
# STOPPING IT
#   Closing the video window just relaunches it. To stop for good:
#       pkill -f start_button.sh; pkill -f button.py
#
# LOG
#   Output goes to button.log next to this script.

# Folder containing button.py and config.ini. button.py reads config.ini from
# the current folder, so the script changes to this folder before starting it.
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Python to run button.py with. With conda, use the environment's python, e.g.
#   PYTHON="$HOME/miniforge3/bin/python3"
#   PYTHON="$HOME/miniforge3/envs/<env name>/bin/python3"
# to set this up (and run pip), you need to python3 -m venv . from this directory
PYTHON="bin/python"

# Seconds to wait before relaunching after button.py exits or crashes.
RESTART_DELAY=10

cd "$APP_DIR" || exit 1

# give the desktop a moment to finish starting before opening a fullscreen window
sleep 5

while true; do
    echo "$(date '+%Y-%m-%d %H:%M:%S') starting button.py" >> button.log
    "$PYTHON" button.py >> button.log 2>&1
    echo "$(date '+%Y-%m-%d %H:%M:%S') button.py exited with code $?; restarting in ${RESTART_DELAY}s" >> button.log
    sleep "$RESTART_DELAY"
done
