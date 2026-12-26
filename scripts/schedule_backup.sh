#!/usr/bin/env bash
source "$(dirname "$0")/local_context.sh"
require_managed_cluster
units="$HOME/.config/systemd/user"
mkdir -p "$units"
name="$cluster-backup"
cat > "$units/$name.service" <<UNIT
[Unit]
Description=Encrypted Deployd PostgreSQL backup for $cluster
[Service]
Type=oneshot
UMask=0077
Environment="PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
Environment=GHOSTSHIP_CLUSTER_NAME=$cluster
Environment=DEPLOYD_BACKUP_DAYS=14
ExecStart="$ROOT/scripts/backup_platform.sh"
UNIT
cat > "$units/$name.timer" <<UNIT
[Unit]
Description=Daily Deployd backup for $cluster
[Timer]
OnCalendar=*-*-* 03:15:00
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl --user daemon-reload
systemctl --user enable --now "$name.timer"
systemctl --user start "$name.service"
systemctl --user list-timers "$name.timer"
