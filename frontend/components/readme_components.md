Dashboard components are shared by the Next.js pages. Start with `network_links.tsx` for operator-controlled private connections, `env_import.tsx` for masked secret import, then `live_log_panel.tsx` for streaming. Components depend on the typed API client in `frontend/lib/ghostship_api.ts`.

For configuration start with env_import.tsx for the masked confirmation flow and project_settings.tsx for the runtime defaults and public CI arguments. Both use the typed dashboard API client.

LiveLogPanel uses same-origin API routes for pod snapshots and EventSource streams. It filters and downloads the current buffer and links to Actions for build output.
