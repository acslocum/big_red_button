# beethoven
This is a raspberry pi self-contained app to run the big red button displays at fortress. It's a port of fortress_scooby.

Check branches for variants

This fork has no idle video. It shows a black screen, waits for the button (any key), then plays a random mp3 from sound_folder.
It drives a GPIO output pin (see output_pin in config.ini) HIGH while the mp3 plays, so it requires a raspberry pi with gpiozero and lgpio installed.
