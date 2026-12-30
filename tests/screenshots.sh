#!/usr/bin/env bash
set -euo pipefail
url=$1
out=$2
mkdir -p "$out"
cat > bashrc <<'RC'
PS1='\[\e[1;36m\]library \[\e[1;32m\]$\[\e[0m\] '
RC

capture() {
    local name=$1 rows=$2 args=$3
    # Capture the real terminal after curl has received the entire document.
    xterm -u8 +lc -fa 'DejaVu Sans Mono' -fs 11 -geometry "80x$rows" -b 20 \
        -fg '#e2e8f0' -bg '#101923' -xrm 'XTerm*color10: #75d8a6' \
        -xrm 'XTerm*color14: #63d7ed' -e script -qefc 'bash --rcfile bashrc -i' "$name.log" &
    local term=$! window
    window=$(xdotool search --sync --onlyvisible --pid "$term" | head -1)
    xdotool windowfocus "$window"
    xdotool type --delay 2 "$args"
    xdotool key Return
    until [[ $(grep -ac "library " "$name.log") -eq 2 ]]; do
        kill -0 "$term"
        sleep 0.05
    done
    import -window "$window" "$out/$name.png"
    xdotool type --delay 2 'exit'
    xdotool key Return
    wait "$term"
}
capture chunks 25 "curl -fsSi --raw $url"
grep -aq "Transfer-Encoding.*: chunked" chunks.log
grep -aq "</ul>" chunks.log
capture gzip 18 "curl -fsSi --compressed $url"
grep -aq "Content-Encoding.*: gzip" gzip.log
grep -aq "</ul>" gzip.log
capture buffered 18 "curl -fsSi --raw ${url}?early"
grep -aq "ETag.*: " buffered.log
grep -aq "Content-Length.*: " buffered.log
grep -aq "</ul>" buffered.log
capture identity 22 "curl -fsSi -H 'Accept-Encoding: gzip;q=0' ${url}?repeat"
grep -aq "Vary.*: Accept-Encoding" identity.log
grep -aq "</ul>" identity.log
if grep -aq "Content-Encoding: gzip" identity.log; then exit 1; fi
