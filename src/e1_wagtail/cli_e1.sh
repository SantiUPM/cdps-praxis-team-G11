#!/usr/bin/env bash
# Llama al programa de Python y le pasa la orden (define, start...)
exec python3 "$(dirname "$0")/cli_e1.py" "$@"