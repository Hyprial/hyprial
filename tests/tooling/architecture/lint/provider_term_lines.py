"""Existing service-grant terms and provider-key imports projected through #163.

These path/line pairs replace the moved service-grant substring rules and the
old daemon provider-key import pattern. Paths are relative to src/mobe.
"""

SERVICE_GRANT_PROVIDER_LINES = (
    ('cli/commands/service/grants.py', '        help="Saved user-provider entry \'<entryId>\' or \'<entryId>:<fieldName>\'.",'),
    ('core/app/identity_facade/types.py', '    from mobe.core.domain.cells.kinds.agent.runtime.secrets import create_user_provider as create_user_provider'),
    ('core/app/identity_facade/types.py', '    from mobe.core.domain.cells.kinds.agent.runtime.secrets import delete_user_provider as delete_user_provider'),
    ('core/app/identity_facade/types.py', '    from mobe.core.domain.cells.kinds.agent.runtime.secrets import read_user_provider_value as read_user_provider_value'),
    ('core/app/identity_facade/types.py', '        update_user_provider_field_if_digest as update_user_provider_field_if_digest,'),
    ('core/app/identity_facade/types.py', "    'decode_invite', 'default_bootstrap', 'default_role_grants_document', 'create_user_provider', 'delete_user_provider', 'derived_proxy_environment', 'desired_generation', 'device_key_path', 'device_record_path',"),
    ('core/app/identity_facade/types.py', "    'protected_directory_author_allowed', 'protected_directory_doc_id', 'protected_directory_node_id', 'read_device_record', 'read_user_provider_value', 'read_home_binding', 'read_identity_admission', 'read_identity_credential',"),
    ('core/app/identity_facade/types.py', "    'update_user_provider_field_if_digest',"),
    ('core/domain/cells/service_grants/consumer/__init__.py', '#   user-provider entry, with the ledger that proves ownership),'),
    ('core/domain/cells/service_grants/consumer/derive.py', '#   "auth" says whether a Key was granted and, if so, under which user-provider'),
    ('core/domain/cells/service_grants/consumer/derive.py', '                f"granted, stored as user-provider entry {entry_id} (field {KEY_FIELD}); "'),
    ('core/domain/cells/service_grants/consumer/derive.py', '                f"--source user-provider --entry-id {entry_id} --field-name {KEY_FIELD} "'),
    ('core/domain/cells/service_grants/consumer/keys.py', '# - The opened Key becomes one user-provider entry, named by the full'),
    ('core/domain/cells/service_grants/consumer/keys.py', '#   provider rename. A private receipt written under the provider lock after'),
    ('core/domain/cells/service_grants/consumer/keys.py', '"""Write, keep and delete the user-provider entry of a granted Key."""'),
    ('core/domain/cells/service_grants/consumer/keys.py', '    create_user_provider,'),
    ('core/domain/cells/service_grants/consumer/keys.py', '    read_user_provider_value,'),
    ('core/domain/cells/service_grants/consumer/keys.py', '    update_user_provider_field_if_digest,'),
    ('core/domain/cells/service_grants/consumer/keys.py', '    """The provider name determined by the grant\'s three stable document identifiers."""'),
    ('core/domain/cells/service_grants/consumer/keys.py', '            raise OSError("could not persist the staged provider publication")'),
    ('core/domain/cells/service_grants/consumer/keys.py', '        return _digest(read_user_provider_value(home, row.entry_id, KEY_FIELD)) == row.digest'),
    ('core/domain/cells/service_grants/consumer/keys.py', '        outcome, info = update_user_provider_field_if_digest('),
    ('core/domain/cells/service_grants/consumer/keys.py', '        create_user_provider(home, entry_id, {KEY_FIELD: text}, before_publish=stage)'),
    ('core/domain/cells/service_grants/consumer/keys.py', '        outcome, _ = update_user_provider_field_if_digest(home, row.entry_id, KEY_FIELD, row.digest)'),
    ('core/domain/cells/service_grants/service.py', '#   read_user_provider_value, so record decoding, route consistency, privacy'),
    ('core/domain/cells/service_grants/service.py', '    read_user_provider_value,'),
    ('core/domain/cells/service_grants/service.py', '        value = read_user_provider_value(home, entry_id, field_name)'),
    ('core/edge/adapters/provider/provider_keys/envelope.py', 'sealed_envelope primitive; this module is the provider-key profile binding.'),
    ('kernel/impl/sealed_envelope/__init__.py', '"""Profile-parameterized sealed envelopes: provider keys (signed) and service grants (unsigned)."""'),
    ('kernel/impl/sealed_envelope/core.py', 'provider-key envelope. HKDF-SHA256 derives each wrapping key from the X25519'),
    ('kernel/impl/sealed_envelope/core.py', 'provider-key byte contract and must not change.'),
    ('kernel/impl/sealed_envelope/profile.py', 'provider-key refusals keep their codes.'),
)

_PROVIDER_KEY_MODULE = 'mobe.core.edge.adapters.provider.provider_key_management'

PROVIDER_KEY_IMPORT_LINES = (
    ('core/app/application/actors/agents_admin/registry_ops.py', f'from {_PROVIDER_KEY_MODULE}.legacy import LEGACY_SECRET_METHODS, NOT_HANDLED, dispatch as dispatch_legacy_secret'),
    ('core/app/application/model_binding/configure/service.py', f'from {_PROVIDER_KEY_MODULE}.launch import launch_resolver'),
    ('core/app/application/netendpoints/endpoints.py', f'    from {_PROVIDER_KEY_MODULE}.launch import launch_resolver'),
    ('core/domain/cells/kinds/org/membership/owner_store.py', f'from {_PROVIDER_KEY_MODULE}.storage.local import ('),
    ('core/domain/cells/kinds/org/membership/owner_store.py', f'from {_PROVIDER_KEY_MODULE}.storage.port import StaleWrite'),
    ('core/edge/api/request_catalog/model/__init__.py', f'    from {_PROVIDER_KEY_MODULE}.ipc import preauthorize'),
    ('core/edge/api/request_catalog/registry.py', f'    from {_PROVIDER_KEY_MODULE}.ipc import ('),
    ('core/edge/api/request_catalog/registry.py', f'    from {_PROVIDER_KEY_MODULE}.examples import EXAMPLES as PROVIDER_KEY_EXAMPLES'),
    ('core/edge/api/request_catalog/setup/__init__.py', f'    from {_PROVIDER_KEY_MODULE}.ipc import preauthorize'),
    ('core/edge/api/request_catalog/setup/__init__.py', f'    from {_PROVIDER_KEY_MODULE}.legacy import _gate_closed'),
    ('core/edge/api/request_catalog/setup/probe.py', f'    from {_PROVIDER_KEY_MODULE}.ipc import preauthorize'),
    ('core/edge/api/request_catalog/setup/probe.py', f'            from {_PROVIDER_KEY_MODULE}.legacy import _gate_closed'),
    ('core/edge/api/request_catalog/setup/routes.py', f'    from {_PROVIDER_KEY_MODULE}.ipc import preauthorize'),
    ('core/edge/api/request_catalog/setup/routes.py', f'    from {_PROVIDER_KEY_MODULE}.legacy import _gate_closed'),
    ('core/engine/transfer/archive/env_credentials.py', f'    from {_PROVIDER_KEY_MODULE}.launch import export_slots'),
)
