# Local platform storage

Start with values.yaml and templates/postgres.yaml. This local Helm release owns one PostgreSQL 16 StatefulSet and a private headless Service. It requires a default dynamic storage class and the POSTGRES_PASSWORD field in the pre-created platform Secret. The data claim survives pod replacement. Cluster deletion destroys local storage.

Install before the platform release. Its pre-install and pre-upgrade migration hook must complete before the API and workers roll out. Keep schema upgrades backward compatible with existing workers during an upgrade.
