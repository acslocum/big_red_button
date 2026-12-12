# big_red_button
This is a pi or mac self-contained app to run the big red button displays at fortress. It's a port of fortress_scooby.

Check branches for variants
## volcano
This branch replaces the button with a USB QR scanner, which acts as a keyboard: each scan types an integer and presses Enter.
It plays one idle video, then a follow-up chosen by what was scanned while it played:
no number plays from `bad_video_folder`, a number not seen since startup plays from `good_video_folder`,
and a repeat plays from `recycled_video_folder`.
Near the end of each idle video it publishes "1" to `mqtt_enable_topic`, and "0" when the video ends.
Set the broker details in config.ini, and the login in secrets.ini.
To take numbers from `mqtt_topic` instead, uncomment the subscribe in `on_connect` in button.py.
