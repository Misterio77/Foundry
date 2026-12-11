usage() {
  printf '%s\n' \
    'Usage: jjw [name] [-c command | -C | -R]' \
    '       jjw --list' \
    '' \
    'Open an interactive shell in a new or existing temporary jjw workspace.' \
    'The last jjw shell to exit offers integration into its invoking workspace, then removes it.' \
    'Names default to a random adjective-animal pair (e.g. quiet-otter).' \
    '' \
    '  -c, --command COMMAND  Run a command in a new workspace; forget/remove on exit' \
    '  -C, --create           Print the absolute new workspace path and retain it' \
    '  -R, --remove           Integrate and remove a named workspace with no active jjw sessions' \
    '      --list             List temporary workspaces available to enter' \
    '  -h, --help             Show this help' \
    '' \
    'Names must match [a-z][a-z0-9-]*. Options may precede or follow the name.' \
    '--create, --command, --remove, and --list are mutually exclusive.' \
    'Without a terminal, use --create or --command; changes stay separate.'
}

fail() {
  printf 'jjw: %s\n' "$*" >&2
  exit 1
}

workspace_name=
command=
mode=shell
while (($#)); do
  case "$1" in
    -h | --help)
      usage
      exit 0
      ;;
    -c | --command)
      [[ "$mode" == shell ]] || fail 'mode options may only be specified once and are mutually exclusive'
      (($# >= 2)) || fail "$1 requires a command string"
      mode='command'
      command=$2
      shift 2
      ;;
    -C | --create | -R | --remove | --list)
      [[ "$mode" == shell ]] || fail 'mode options may only be specified once and are mutually exclusive'
      case "$1" in
        -C | --create) mode=create ;;
        -R | --remove) mode=remove ;;
        --list) mode=list ;;
      esac
      shift
      ;;
    -*) fail "unknown option: $1" ;;
    *)
      [[ -z "$workspace_name" ]] || fail 'expected at most one workspace name'
      [[ "$1" =~ ^[a-z][a-z0-9-]*$ ]] || fail 'names must match [a-z][a-z0-9-]*'
      workspace_name=$1
      shift
      ;;
  esac
done

if [[ "$mode" == remove && -z "$workspace_name" ]]; then
  fail '--remove requires a workspace name'
fi

if [[ "$mode" == shell ]] && [[ ! -t 0 ]]; then
  fail 'opening a shell requires a terminal; use --command or --create'
fi

root=$(jj root)
workspace_base=$(realpath -m -- "${TMPDIR:-/tmp}/jj-workspaces")
workspace_dir="$workspace_base/$(basename "$root")"
workspace_names=$(jj --ignore-working-copy --color=never --no-pager workspace list -T 'name ++ "\n"')

workspace_root() {
  jj -R "$root" --ignore-working-copy workspace root --name "$1"
}

enterable_path() {
  local path
  [[ "$1" =~ ^[a-z][a-z0-9-]*$ ]] || return 1
  path=$(workspace_root "$1" 2>/dev/null) || return 1
  [[ "$path" != "$root" && "$(dirname "$(dirname "$path")")" == "$workspace_base" &&
    "${path##*/}" == "$1" && -d "$path/.jj" && "$(realpath -e -- "$path")" == "$path" ]] || return 1
  printf '%s\n' "$path"
}

if [[ "$mode" == list ]]; then
  [[ -z "$workspace_name" ]] || fail '--list does not take a workspace name'
  while IFS= read -r name; do
    if enterable_path "$name" >/dev/null; then
      printf '%s\n' "$name"
    fi
  done <<< "$workspace_names"
  exit 0
fi

relative_dir=$(realpath --relative-to="$root" .)
invoking_change=$(jj -R "$root" log --no-graph -r @ -T change_id)
workspace_path=

name_registered() {
  [[ $'\n'"$workspace_names"$'\n' == *$'\n'"$1"$'\n'* ]]
}

name_taken() {
  [[ -e "$workspace_dir/$1" || -L "$workspace_dir/$1" ]] || name_registered "$1"
}

if [[ "$mode" == remove ]]; then
  workspace_path=$(workspace_root "$workspace_name")
  [[ "$workspace_path" != "$root" ]] || fail 'cannot remove the invoking workspace'
elif [[ "$mode" == shell && -n "$workspace_name" ]] && name_registered "$workspace_name"; then
  workspace_path=$(enterable_path "$workspace_name") || fail "not an enterable jjw workspace: $workspace_name"
  [[ -d "$workspace_path/$relative_dir" ]] || relative_dir=.
elif [[ -n "$workspace_name" ]]; then
  ! name_taken "$workspace_name" || fail "workspace name or path already exists: $workspace_name"
else
  adjectives=(bright calm clever copper cozy crisp daring gentle golden hazy jolly keen lively lucky mellow misty nimble quiet silver sleepy soft sunny swift wild)
  animals=(badger bat bear beetle bison crane deer falcon finch fox gecko hare heron lynx moth mouse newt otter owl panda raven seal toad wren)
  for ((attempt = 0; attempt < 100; attempt++)); do
    workspace_name="${adjectives[RANDOM % ${#adjectives[@]}]}-${animals[RANDOM % ${#animals[@]}]}"
    if ! name_taken "$workspace_name"; then
      break
    fi
  done
  ! name_taken "$workspace_name" || fail 'could not find an unused workspace name; specify one explicitly'
fi
if [[ -z "$workspace_path" ]]; then
  workspace_path="$workspace_dir/$workspace_name"
  mkdir -p "$workspace_dir"
  jj -R "$root" workspace add "$workspace_path" --name "$workspace_name" >&2
fi

if [[ "$mode" == create ]]; then
  printf '%s\n' "$workspace_path"
  exit 0
fi

exec {workspace_fd}<"$workspace_path"

workspace_still_exists() {
  [[ "$workspace_path" -ef "/proc/self/fd/$workspace_fd" &&
    "$(workspace_root "$workspace_name" 2>/dev/null)" == "$workspace_path" ]]
}

lock_for_cleanup() {
  local status
  flock --exclusive --nonblock --conflict-exit-code 75 "$workspace_fd" || {
    status=$?
    [[ "$status" == 75 ]] || fail "could not lock workspace $workspace_name"
    return 1
  }
}

shell_status=0
if [[ "$mode" == remove ]]; then
  lock_for_cleanup || fail "workspace has an active session or cleanup: $workspace_name"
  workspace_still_exists || fail "workspace no longer exists: $workspace_name"
else
  flock --shared "$workspace_fd"
  workspace_still_exists || fail "workspace no longer exists: $workspace_name"
  printf 'jjw: entering %s (%s)\n' "$workspace_name" "$workspace_path" >&2
  (
    exec {workspace_fd}<&-
    cd "$workspace_path/$relative_dir" || exit 1
    if [[ "$mode" == command ]]; then
      "${SHELL:-bash}" -c "$command"
    else
      "${SHELL:-bash}" -i
    fi
  ) || shell_status=$?

  # Drop our lease before competing for cleanup; another session may still be open.
  flock --unlock "$workspace_fd"
  if ! lock_for_cleanup || ! workspace_still_exists; then
    exit "$shell_status"
  fi
fi

# Snapshot the workspace, then account for concurrent changes to the invoking workspace.
jj -R "$workspace_path" status >/dev/null
jj -R "$root" workspace update-stale
base=$(jj -R "$workspace_path" log --no-graph -r "fork_point($invoking_change | @)" -T commit_id)

if [[ -n "$(jj -R "$workspace_path" diff --from "$base" --to @ --summary)" ]]; then
  printf '\njjw: changes produced in %s:\n\n' "$workspace_name" >&2
  jj -R "$workspace_path" diff --from "$base" --to @

  imported_change=$(
    jj -R "$workspace_path" log --no-graph \
      -r 'heads(first_ancestors(@) & ~empty())' -T change_id
  )
  printf '\n' >&2
  if [[ "$mode" == remove ]] || { [[ -t 0 ]] &&
    read -r -p "Integrate changes into the invoking workspace? [y/N] " confirm &&
    [[ "$confirm" =~ ^[Yy]$ ]]; }; then
    jj -R "$root" rebase -s "$invoking_change" -d "$imported_change"
    result="integrated changes into the invoking workspace"
  else
    result="left change $imported_change separate for later review"
  fi
else
  result="removed workspace $workspace_name"
fi

if jj -R "$root" workspace forget "$workspace_name"; then
  rm -rf -- "$workspace_path"
  echo "jjw: $result" >&2
else
  echo "jjw: failed to forget workspace $workspace_name; keeping $workspace_path" >&2
fi

exit "$shell_status"
