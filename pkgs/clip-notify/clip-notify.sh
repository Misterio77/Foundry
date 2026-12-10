#!/usr/bin/env bash

case "${CLIPBOARD_STATE:-}" in
  nil|clear) exit 0 ;;
  sensitive) preview='Sensitive value copied' ;;
  *)
    mimes=$(wl-paste -l)
    if [[ $mimes == *text/secret* ]]; then
      preview='Sensitive value copied'
    elif [[ $mimes == *text/plain* ]]; then
      preview=$(head -c 4097 | awk '
        { if (NR <= 5) first[NR] = $0; last = $0; bytes += length($0) + 1 }
        END {
          for (i = 1; i <= NR && i <= (NR > 5 ? 3 : 5); i++) print first[i]
          if (NR > 5) print "[[ " NR-4 " more lines... ]]\n" last
          if (bytes > 4096) print "[…]"
        }')
    else
      size=$(wc -c | numfmt --to=iec)
      preview="[[ $size, ${mimes%%$'\n'*} ]]"
    fi ;;
esac

notify-send -i edit-copy -t 2000 -- 'Copied to Clipboard:' "$preview"
