# The sentinel keeps command substitution from stripping trailing newlines.
original=$(wl-paste --no-newline --type text && printf .)
unwrapped=$(printf '%s' "${original%.}" | perl -CS -0777 -pe 's/(?<=\S)\h*\r?\n\h*(?=\S)/ /g' && printf .)

if [[ "$original" != "$unwrapped" ]]; then
    printf '%s' "${unwrapped%.}" | wl-copy --type 'text/plain;charset=utf-8'
fi
