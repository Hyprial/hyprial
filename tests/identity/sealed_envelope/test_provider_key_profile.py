"""Provider-key bytes and behaviour survive the move onto the sealed-envelope primitive.

Decision (service grant sealed envelope, 2026-11-26):
provider_key_baseline.json was written by the provider-key code at ef4f983a24,
before the refactor, with fixed randomness. The contract vector is built
independently by the provider-key tests. Both must still verify, open and
reproduce byte for byte.

Decision (product rename, 2026-12-04): the baseline's two envelopes were
recorded again. The signing purpose and the wrap domain both carry the
product name, so the rename moved every ``wrappedDek`` (the wrap domain is
part of the key derivation's ``info``) and every ``sealedBy`` signature.
The headers, the payloads and the recorded random values are the ones the
old code wrote: the replay feeds exactly the recorded inputs to ``seal`` and
``reseal`` and nothing else is drawn. This is a breaking move for stored
envelopes, ruled with the rename; the old bytes stay in history.
"""
import base64
import hashlib
import json

import pytest

raw = base64.b64decode


def test_baseline_envelopes_still_verify_and_open(provider, vector, baseline, materials):
    _, owner, _ = materials
    secret = {"single": raw(baseline["single"]["secret"]), "reseal": raw(vector["secret"])}
    for name, indexes in (("single", [1]), ("reseal", [0, 1])):
        envelope = baseline[name]["envelope"]
        assert provider.verify_envelope(envelope, owner_key=owner) == envelope
        for index in indexes:
            row = vector["recipients"][index]
            assert provider.open_envelope(envelope, owner_key=owner, recipient_key_id=row["keyId"],
                                          private_key=raw(row["private"])) == secret[name]
            provider.unwrap_check(envelope, owner_key=owner, recipient_key_id=row["keyId"],
                                  private_key=raw(row["private"]))


def test_seal_reproduces_baseline_bytes(provider, baseline, materials, entropy):
    signer, _, recipients = materials
    case = baseline["single"]
    entropy(case["randomValues"])
    sealed = provider.seal(raw(case["secret"]), header=case["header"],
                           recipients=[recipients[i] for i in case["recipientIndexes"]], signer=signer)
    assert sealed == case["envelope"]


def test_reseal_reproduces_baseline_bytes(provider, vector, baseline, materials, entropy):
    signer, owner, recipients = materials
    case = baseline["reseal"]
    row = vector["recipients"][case["recipientIndex"]]
    entropy(case["randomValues"])
    sealed = provider.reseal(vector["envelope"], owner_key=owner, recipient_key_id=row["keyId"],
                             private_key=raw(row["private"]), signer=signer,
                             recipients=[recipients[i] for i in case["recipientIndexes"]],
                             created_at=case["createdAt"])
    assert sealed == case["envelope"]


def test_provider_key_binding_runs_on_the_primitive(sealed):
    from mobe.core.edge.adapters.provider.provider_keys import envelope

    profile = envelope.PROFILE
    assert isinstance(profile, sealed.Profile)
    assert profile.wrap_domain == b"mobe/provider-key/wrap/v1"
    assert profile.signature is not None
    assert profile.reject_weak_recipients is False
    assert profile.header_fields == frozenset(
        {"v", "alg", "wrap", "provider", "keyId", "owner", "dekVersion", "createdAt"})


def test_profile_rejects_weak_recipients_by_default(sealed):
    profile = sealed.Profile(
        name="default-check", wrap_domain=b"mobe/test/wrap/v1",
        header_fields=frozenset({"v"}), check_header=lambda h: None,
        signature=None, error=ValueError, invalid="INVALID", unseal="UNSEAL",
        missing="MISSING", argument="ARGUMENT",
    )
    assert profile.reject_weak_recipients is True


def test_unwrap_row_helper_is_removed(sealed, sealed_core):
    from mobe.core.edge.adapters.provider.provider_keys import envelope

    assert not hasattr(sealed, "unwrap_row")
    assert not hasattr(sealed_core, "unwrap_row")
    assert not hasattr(envelope, "_unwrap")


def test_primitive_with_provider_profile_reproduces_contract_vector(sealed_core, vector, materials, entropy):
    from mobe.core.edge.adapters.provider.provider_keys import envelope

    signer, owner, recipients = materials
    entropy(vector["randomValues"])
    value = sealed_core.seal(envelope.PROFILE, raw(vector["secret"]), header=vector["envelope"]["header"],
                             recipients=recipients, signer=signer)
    assert value == vector["envelope"]
    row = vector["recipients"][1]
    assert sealed_core.open(envelope.PROFILE, value, owner_key=owner, recipient_key_id=row["keyId"],
                            private_key=raw(row["private"])) == raw(vector["secret"])


def test_signed_profile_refuses_a_missing_signer(sealed_core, vector, materials):
    from mobe.core.edge.adapters.provider.provider_keys import envelope

    _, _, recipients = materials
    with pytest.raises(envelope.Error) as caught:
        sealed_core.seal(envelope.PROFILE, b"synthetic", header=vector["envelope"]["header"],
                         recipients=recipients, signer=None)
    assert caught.value.code == "PROVIDER_KEY_SIGNATURE_INVALID"


def test_signed_profile_refuses_an_unsigned_envelope(provider, vector, materials):
    _, owner, _ = materials
    unsigned = {key: vector["envelope"][key] for key in ("header", "recipients", "payload")}
    with pytest.raises(provider.Error) as caught:
        provider.verify_envelope(unsigned, owner_key=owner)
    assert caught.value.code == "PROVIDER_KEY_SIGNATURE_INVALID"


@pytest.mark.parametrize("public", [bytes(32), bytes([1]) + bytes(31)], ids=["zero", "one"])
def test_provider_profile_keeps_its_weak_recipient_code(provider, vector, materials, public):
    from mobe.core.domain.cells.kinds.user.user_key.encryption.crypto import key_id

    signer, _, _ = materials
    weak = provider.Recipient(key_id(public), public)
    with pytest.raises(provider.Error) as caught:
        provider.seal(b"synthetic", header=vector["envelope"]["header"], recipients=[weak], signer=signer)
    assert caught.value.code == "PROVIDER_KEY_UNSEAL_FAILED"


NAME_FREE_BASELINE = {
    "single": "f0f30b2f8e7205e03527d2e748a2c7bbe2408fcc369e26c87a8819f7c60dcdee",
    "reseal": "0200fb4fd5628e8fcab4045b032e611380ca6dafda7413b9d3c1affe0eb801d4",
}


def _name_free(case):
    """The case without the two parts that carry the product name."""
    envelope = {key: value for key, value in case["envelope"].items() if key != "sealedBy"}
    envelope["recipients"] = [
        {key: row[key] for key in ("epk", "nonce", "recipientKeyId")} for row in envelope["recipients"]
    ]
    return {**{key: value for key, value in case.items() if key != "envelope"}, "envelope": envelope}


@pytest.mark.parametrize("name", sorted(NAME_FREE_BASELINE))
def test_the_rerecorded_baseline_keeps_what_the_old_code_wrote(baseline, name):
    """Only ``wrappedDek`` and the signature moved with the rename.

    The digest is over the baseline as the code at ef4f983a24 wrote it,
    without ``wrappedDek`` and ``sealedBy``: the header, the payload, the
    recipient ephemeral keys and nonces, the secret, the recorded random
    values and the recipient choices.
    """
    canonical = json.dumps(_name_free(baseline[name]), sort_keys=True, separators=(",", ":")).encode()

    assert hashlib.sha256(canonical).hexdigest() == NAME_FREE_BASELINE[name]
