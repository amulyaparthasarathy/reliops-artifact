# Tool gateway

The [contract](contract.py) defines typed inputs. The [engine](engine.py) checks the episode binding, request identity, permitted resources, mutation limits and preconditions. The [journal](journal.py) records requests, observation offers and confirmed deliveries. These events let a grader reconstruct what had reached the actor when it first requested repair.

The installed example supplies an in-memory API. The [portable fixture gateway](../../../scripts/portable/fixture_gateway.py) prepares a scoped connection for the staged gateway on a real installation. Follow the [scoring tests](../../../tests/p4/test_scoring.py) from the [contributor guide](../../../CONTRIBUTING.md) to exercise this interface locally.
