# beethoven
This is a raspberry pi self-contained app to run the big red button displays at fortress. It's a port of fortress_scooby.

Check branches for variants

This fork drives a GPIO output pin (see output_pin in config.ini) HIGH while a non-idle video plays, so it requires a raspberry pi with gpiozero and lgpio installed.
