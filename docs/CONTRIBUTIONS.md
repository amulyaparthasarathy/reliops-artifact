# Contributions

Amulya Parthasarathy directed the study, chose the accepted delivery scope and reviewed the six case interpretations. The canonical development history attributes substantial implementation, testing and packaging work to Codex, advisory review to ChatGPT and a cross-check to Claude. [AI assistance](../AI_USAGE.md)

| Component | Project work | Inspect |
| --- | --- | --- |
| Agent and tool gateway | Receipt-ordered actor/relay protocol, schema validation, bounded reads and repairs, request journal | [Relay](../src/reliops/agent/relay.py), [engine](../src/reliops/gateway/engine.py) |
| Evaluation and control | Fault activation, independent support and functional graders, protected-state checks, delayed writes and reset | [Environment](../src/reliops/environment/README.md), [graders](../src/reliops/evaluation/README.md) |
| Treatment assignment | Six-condition policy, verified memory bytes, separate common guidance and dispatch records | [Memory verification](../src/reliops/memory/verified.py), [protocol](../src/reliops/agent/m2_protocol.py) |
| Application fixture | Project-specific chart values, source verification, fixture, isolation and reset around externally acquired application code | [Application](../infra/socialnetwork/README.md) |
| Analysis and release | Admitted populations, retained failures, evidence joins, reproducible claims, visualizations and installed example | [Evidence](final/README.md), [reader results](VALIDATION.md) |

Third-party authors retain credit for the upstream application, charts, images, Python libraries and tools. The [component inventory](../THIRD_PARTY_NOTICES.md) describes their acquisition and applicable rights boundaries.
