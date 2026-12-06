# Historical memory assignment

The [assignment reader](verified.py) checks source bytes and pairing for the memory conditions in the development study. The actor receives the assigned bytes. Trusted selection metadata and reviewer rationale stay outside its inputs. The [memory delivery tests](../../../tests/p7/test_memory_delivery.py) exercise exact pairing, empty-memory conditions and changed or ambiguous inputs.

The later portable acceptance fixes condition B with zero memory bytes. See its [freeze contract](../../../scripts/portable/run.py).
