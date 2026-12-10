#!/bin/sh
set -eu
bundle=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
pkexec /usr/bin/python3 "$bundle/session.py" stop
zenity --info --title='Support USB' --text='The support session has stopped.'
