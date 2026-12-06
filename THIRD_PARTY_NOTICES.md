# Component origins and redistribution

## SocialNetwork and its chart

The application lock identifies SREGym/SREGym-applications commit `b2006cb6458785c1b353d0fd1753db7fe3a30795`. Its SocialNetwork application builds on DeathStarBench. Review of the pinned tree found no applicable license file at the repository root, along the path to the two templates, or in their file headers. The SREGym harness and DeathStarBench have distinct repositories and terms. The offline reader requires neither template. [Pinned chart](https://github.com/SREGym/SREGym-applications/tree/b2006cb6458785c1b353d0fd1753db7fe3a30795/socialNetwork/helm-chart/socialnetwork) · [Source lock](infra/socialnetwork/source.lock.json)

The destination includes the project's configuration overlay and five inserted YAML lines. The patch records paths, positions and before/after Git blob identities for `_baseDeployment.tpl` and `_baseNginxDeployment.tpl`. It contains zero context lines and zero removed lines. The modified files, original templates, vendored chart archives, image layers and tool binaries are acquired separately. The literal source text previously included as patch context is retained privately. Obtain upstream materials under their applicable terms. Before any future vendoring, establish permissions for the exact files and carry the required notices. [Project patch](infra/socialnetwork/pod-policy.patch) · [Acquisition and verification](infra/socialnetwork/prepare.sh)

## Fonts and figures

The tested Matplotlib 3.11.2 wheel supplies DejaVu Sans and DejaVu Sans Bold under `matplotlib/mpl-data/fonts/ttf/`. The four shipped PDFs contain DejaVu subsets. The PNG contains rendered pixels and the panel SVGs use text. Bitstream Vera components carry the Bitstream notice, Arev contributions carry the Tavmjong Bah notice, and DejaVu changes are public domain. The terms permit reproduction and distribution with the copyright, trademark and permission notices. They impose naming conditions on modifications, restrictions on selling font copies alone and restrictions on promotional use of names. Keep the full notice with redistributed assets. The accompanying file is byte-identical to `LICENSE_DEJAVU` from the pinned wheel. [Complete bundled notice](reproducibility/notices/LICENSE_DEJAVU) · [Upstream terms](https://dejavu-fonts.github.io/License.html) · [Wheel inventory](reproducibility/reader-dependencies.csv)

## Other components

| Component | Distribution in this candidate | Decision or obligation |
| --- | --- | --- |
| ReliOps code, prose, synthetic fixtures and curated research data | Owner-directed project material, including AI-assisted implementation and packaging | The approved component scope covers eligible original contributions. [Contributions](docs/CONTRIBUTIONS.md) |
| Python, rendering and provider packages | Pins, integration code and distribution metadata. Wheels are obtained separately. | Review each distributor's terms before bundling. [Reader lock](requirements-reader.lock) |
| Application containers, Helm and crane | Registry references, version pins, digest checks and acquisition logic | Keep image-specific and tool-specific terms with separately acquired binaries. [Application integration](infra/socialnetwork/README.md) |
| GitHub Actions checkout and upload-artifact | References to the pinned official actions | The runner acquires action code under upstream terms. [Workflow](.github/workflows/offline-reader.yml) |

## External provider catalog

The historical OpenRouter endpoint inventory is excluded. Its original file SHA-256 is `fd5ec718695bc4c17699e18a53fc79d352350b53eb6e1b261c126188cc3ebb37`. Independently acquired provider data remains subject to its applicable terms. [Catalog disposition and consumers](docs/MIGRATION.md#provider-catalog) · [OpenRouter terms](https://openrouter.ai/terms)
