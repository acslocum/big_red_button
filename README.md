# big_red_button
This is a pi or mac self-contained app to run the big red button displays at fortress. It's a port of fortress_scooby.

Check branches for variants
## volcano
This branch replaces the button with an MQTT subscription. Each message on `mqtt_topic` should be an integer.
It plays one idle video, then a follow-up chosen by what arrived over MQTT while it played:
no number plays from `bad_video_folder`, a number not seen since startup plays from `good_video_folder`,
and a repeat plays from `recycled_video_folder`.
Set the broker details in config.ini.
