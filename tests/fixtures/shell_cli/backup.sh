#!/usr/bin/env bash
set -e
rsync -a "$1" "$2"
