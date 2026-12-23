#!/usr/bin/env bash
# Stands in for the date of Ubuntu 26.04, uutils 0.10.0, which drops the zeros the milliseconds of %3N start with: 69 ms
# come out as 690, and 7 ms as 700. Anything else is up to the date of this system.
# Usage: as date, with its format last
format=${*: -1}
if [[ $format != +*%3N* ]]; then
    command -p date "$@"
    exit
fi
nanos=$(command -p date "${@:1:$#-1}" +%N) || exit
digits=${nanos#"${nanos%%[1-9]*}"}000
command -p date "${@:1:$#-1}" "${format//%3N/${digits:0:3}}"
