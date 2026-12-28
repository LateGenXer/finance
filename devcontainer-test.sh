#!/bin/bash
#
# Copyright (c) 2025-2026 LateGenXer
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Test the dev container like VS Code would use it:
# - build and start the container described by .devcontainer/devcontainer.json
# - run its lifecycle commands, which set up the uv environment
# - run the test suite inside the container
# - run postAttachCommand, which starts the app, and forward its port
# - run the production tests from the host against the forwarded port
#
# Extra arguments are passed to the pytest inside the container, e.g.:
#
#   ./devcontainer-test.sh -m 'not live'
#

set -eu

cd "$(dirname "$0")"

docker_tag=lategenxer
workspace=/workspaces/$(basename "$PWD")

if ! docker buildx version >/dev/null
then
    echo 'error: docker buildx plugin required (sudo apt install docker-buildx)' >&2
    exit 1
fi

# The production tests need a branch to compare the app's commit against
branch=$(git symbolic-ref --short HEAD)


#
# Read devcontainer.json, as shell variables
#
# https://containers.dev/implementors/json_reference/
#

config=$(python3 - "$PWD" "$workspace" <<'EOF_PY'
import json
import os.path
import re
import shlex
import sys

local, container = sys.argv[1:]

with open('.devcontainer/devcontainer.json', 'rt') as stream:
    text = stream.read()

# Strip comments and trailing commas, but not inside strings
string = r'"(?:\\.|[^"\\])*"'
text = re.sub(string + r'|//[^\n]*|/\*.*?\*/', lambda m: m[0] if m[0][0] == '"' else ' ', text, flags=re.DOTALL)
text = re.sub(string + r'|,(?=\s*[]}])', lambda m: m[0] if m[0][0] == '"' else '', text)

variables = {
    'localWorkspaceFolder': local,
    'localWorkspaceFolderBasename': os.path.basename(local),
    'containerWorkspaceFolder': container,
    'containerWorkspaceFolderBasename': os.path.basename(container),
}

def expand(value):
    if isinstance(value, str):
        return re.sub(r'\$\{([^}]*)\}', lambda m: variables[m[1]], value)
    if isinstance(value, list):
        return [expand(v) for v in value]
    if isinstance(value, dict):
        return {k: expand(v) for k, v in value.items()}
    return value

config = expand(json.loads(text))

def assign(name, values):
    print(f'{name}=({shlex.join(str(v) for v in values)})')

# Only concern the editor
for name in ('name', 'customizations', 'portsAttributes'):
    config.pop(name, None)

build = config.pop('build')
context = os.path.join('.devcontainer', build.pop('context', '.'))
dockerfile = os.path.join('.devcontainer', build.pop('dockerfile'))
assign('build_args', ['-f', dockerfile, context])

user = config.pop('remoteUser', None)
env = config.pop('remoteEnv', {})
assign('exec_args', (['-u', user] if user else []) + [arg for k, v in env.items() for arg in ('-e', f'{k}={v}')])

ports = config.pop('forwardPorts')
assert ports and all(isinstance(port, int) for port in ports), 'forwardPorts must be port numbers'
assign('ports', ports)

for name in ('onCreateCommand', 'updateContentCommand', 'postCreateCommand', 'postStartCommand', 'postAttachCommand'):
    command = config.pop(name, [])
    if isinstance(command, str):
        command = ['/bin/sh', '-c', command]
    assert isinstance(command, list), f'{name}: parallel commands are not supported'
    assign(name, command)

# Don't pretend to test what is ignored
unsupported = [*config, *(f'build.{name}' for name in build)]
if unsupported:
    sys.exit(f'error: unsupported in devcontainer.json: {", ".join(unsupported)}')
EOF_PY
)
eval "$config"

# shellcheck disable=SC2154  # set by eval
: "${build_args[@]}" "${exec_args[@]}" "${ports[@]}" "${postAttachCommand[@]}"


#
# Build and start the container
#

log () {
    printf '\n=== %s\n' "$*"
}

log "Building $docker_tag"
docker buildx build --load -t "$docker_tag" "${build_args[@]}"

# Let Docker pick free host ports, as the usual ones might be in use
publish_args=()
for port in "${ports[@]}"
do
    publish_args+=(-p "127.0.0.1::$port")
done

log 'Starting container'
container=$(docker run --rm --init --detach -v "$PWD:$workspace" -w "$workspace" "${publish_args[@]}" "$docker_tag" sleep 1h)
trap 'docker stop "$container" >/dev/null' EXIT
# Clean up when interrupted too
trap 'exit 130' INT
trap 'exit 143' HUP TERM

tty_args=(-i)
if [ -t 0 ] && [ -t 1 ]
then
    tty_args+=(-t)
fi

docker_exec () {
    docker exec "${exec_args[@]}" -w "$workspace" "$@"
}

for name in onCreateCommand updateContentCommand postCreateCommand postStartCommand
do
    declare -n command=$name
    if [ ${#command[@]} -gt 0 ]
    then
        log "$name: ${command[*]}"
        docker_exec "${tty_args[@]}" "$container" "${command[@]}"
    fi
done


#
# Test inside the container
#

log 'Testing inside the container'
docker_exec "${tty_args[@]}" "$container" uv run pytest -n auto "$@"


#
# Start the app, and forward its port
#

# Docker forwards ports to the container's external address, but the app only
# listens on its localhost.  VS Code relays the connections, so do the same.
relay='
import asyncio, socket, sys

async def copy(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()

async def main(port):
    async def handle(reader, writer):
        try:
            app_reader, app_writer = await asyncio.open_connection("localhost", port)
        except OSError:
            writer.close()
            return
        await asyncio.gather(copy(reader, app_writer), copy(app_reader, writer))

    server = await asyncio.start_server(handle, socket.gethostbyname(socket.gethostname()), port)
    await server.serve_forever()

asyncio.run(main(int(sys.argv[1])))
'
for port in "${ports[@]}"
do
    docker exec --detach "$container" python3 -c "$relay" "$port"
done

log "postAttachCommand: ${postAttachCommand[*]}"
docker_exec "$container" "${postAttachCommand[@]}" </dev/null &
app=$!

# The first port is the app's
site=http://$(docker port "$container" "${ports[0]}/tcp")
deadline=$((SECONDS + 60))
until curl -sf -o /dev/null --max-time 5 "$site/_stcore/health"
do
    if ! kill -0 "$app" 2>/dev/null
    then
        echo 'error: postAttachCommand exited' >&2
        exit 1
    fi
    if [ "$SECONDS" -ge "$deadline" ]
    then
        echo "error: no reply from $site" >&2
        exit 1
    fi
    sleep 0.5
done


#
# Test from the host
#

# The production tests wait for the site to run the latest commit on GitHub.
# Have git look it up in this repository instead, as it may not be pushed.
log "Testing $site"
GIT_CONFIG_COUNT=1 \
GIT_CONFIG_KEY_0="url.$PWD.insteadOf" \
GIT_CONFIG_VALUE_0=https://github.com/LateGenXer/finance.git \
    uv run pytest tests/test_selenium.py --production --site "$site" --branch "$branch"

log 'Success'
