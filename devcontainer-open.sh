#!/bin/sh
# Open the current directory in a remote container.
# https://stackoverflow.com/a/68787290
exec code --folder-uri="vscode-remote://dev-container+$(pwd | tr -d '\n' | xxd -c 256 -p)/workspaces/$(basename "$(pwd)")"
