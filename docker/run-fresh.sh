#!/bin/sh
set -eu

cleanup() {
    trap - EXIT INT TERM HUP
    printf '\nRemoving Poolfolio containers, network, database volume, and local app image...\n'
    docker compose down --volumes --remove-orphans --rmi local
}

trap cleanup EXIT INT TERM HUP
docker compose up --build
