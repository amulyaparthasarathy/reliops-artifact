# Actor, relay and provider worker

The [actor](actor.py) receives the model's bounded decision and acknowledges observations. The [relay](relay.py) compares that decision with the provider response, passes the checked request to the gateway and records delivery only after matching the actor's receipt and the gateway's acknowledgement.

The portable [relay entry point](../../../scripts/portable/run_relay.py) constructs the fixed evidence-on, no-memory transcript. The [provider entry point](../../../scripts/portable/run_worker.py) reads the designated direct OpenAI credential and sends the native request. The actor receives neither the provider key nor a Kubernetes credential. See the [coupled role tests](../../../tests/portable/test_integration.py) and [developer setup](../../../CONTRIBUTING.md).
