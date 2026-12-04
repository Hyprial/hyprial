"""Synthetic examples shared by the published contract and its mock."""

from mobe.kernel import MethodExample, MethodExampleError, MethodExampleSet, ipc_errors


_REF = {"provider": "example", "keyId": "sample-key-id"}
_OP = {"operationId": "example-flow"}
_WAITING = {
    **_OP,
    "state": "waiting",
    "verificationUrl": "https://example.test/device",
    "userCode": "AB-CD",
}
_EXAMPLES = {
    "list": (
        {},
        {
            "providers": [
                {
                    "provider": "example",
                    "enabled": True,
                    "keys": [{"keyId": "sample-key-id", "enabled": True}],
                    "accounts": [],
                }
            ]
        },
    ),
    "login": ({"provider": "example", "kind": "subscription"}, _WAITING),
    "logout": (_REF, {**_REF, "state": "removed"}),
    "login.status": (_OP, _WAITING),
    "login.cancel": (_OP, {**_OP, "accepted": True}),
    "login.callback": (
        {**_OP, "callbackUrl": "https://example.test/callback"},
        {**_OP, "state": "done"},
    ),
}


def examples(action, params, result):
    cases = [
        MethodExample(
            "accepted", "success", "Local operator request.", params, result=result
        ),
        MethodExample(
            "invalid",
            "invalid-params",
            "Unexpected parameter.",
            {"extra": True},
            error=MethodExampleError(
                ipc_errors.INVALID_ARGUMENT, "Unexpected parameter."
            ),
        ),
        MethodExample(
            "unavailable",
            "domain-error",
            "Account service unavailable.",
            params,
            error=MethodExampleError(
                ipc_errors.SERVICE_UNAVAILABLE, "Model account service unavailable."
            ),
        ),
    ]
    cases.append(
        MethodExample(
            "denied",
            "domain-error",
            "Only an admitted local operator may access accounts.",
            params,
            error=MethodExampleError(
                ipc_errors.CALLER_NOT_AUTHORIZED, "Operator required."
            ),
        )
    )
    if action == "list":
        cases.append(
            MethodExample(
                "empty",
                "empty",
                "No providers configured.",
                {},
                result={"providers": []},
                reason="The catalog can be empty.",
            )
        )
    return MethodExampleSet(
        "user.provider." + action,
        cases=tuple(cases),
        empty_not_applicable=None
        if action == "list"
        else "A successful operation has a receipt.",
    )


EXAMPLES = tuple(
    examples(action, params, result) for action, (params, result) in _EXAMPLES.items()
)
