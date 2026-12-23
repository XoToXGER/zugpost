#!/bin/sh
export PYTHONPATH="/usr/share/zugpost${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python -m zugpost "$@"
