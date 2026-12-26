#!/usr/bin/env bash
source "$(dirname "$0")/local_context.sh"
require_managed_cluster
k3d cluster stop "$cluster"
