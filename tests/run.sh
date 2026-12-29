#!/bin/sh
# Runs compare.py for all formats, three processes at a time.
# usage: [PYTHON=path/to/python] tests/run.sh PLUGIN [compare.py options]
cd "$(dirname "$0")/.." || exit 1
plugin=$1; shift
py=${PYTHON:-python3}
printf '%s\n' GRAY8,YUV420P8,YUV422P8,YUV440P8 YUV444P8,YUV420P10,YUV444P16,GRAY16 YUV420PS,YUV444PS,YUV420P12 |
    xargs -P 3 -I{} "$py" tests/compare.py --plugin "$plugin" --fmt {} "$@"
