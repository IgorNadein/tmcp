# Licensing and provenance

TMCP is a multi-component distribution, not a single-license codebase. This inventory documents the existing license evidence; it does not grant new rights, replace upstream licenses, or impose additional restrictions.

| Component | Existing license evidence |
| --- | --- |
| `native/` | Modified Termux-MCP 0.11.4; GNU AGPL v3. See [license](native/LICENSE) and [provenance](native/PROVENANCE.md). |
| `auth-proxy/` | Modified MCP Auth Proxy; MIT, copyright SigBit Lab. See [license](auth-proxy/LICENSE) and [provenance](docs/AUTH-PROXY.md). |
| `ui/` | The package manifest identifies ISC. A separate license notice and confirmation of rights and scope are still needed; the metadata is not a blanket license for generated or upstream material. |
| Installer, CLI, project documentation and branding | No separate, confirmed blanket license grant is documented here. Review file provenance and applicable upstream terms before redistribution. |
| Themes, bundled resources and external dependencies | May be subject to their own terms; review source and dependency notices before redistributing artifacts. |

## Distribution notes

Preserve copyright and license notices and comply with the applicable license for each component. The AGPL-covered work remains subject to its corresponding-source obligations, including the network-interaction requirement where applicable. Independent MIT material remains subject to its MIT terms. This inventory does not declare that all components form independent works or resolve compatibility questions.

The portable pilot was published as a snapshot; it does not include the full local development or upstream commit history. Upstream attribution remains in the component directories.

## Review status

This is a preliminary source inventory, not a completed dependency, ownership or legal audit. Review the standalone UI and packaging code, embedded HTML resources, theme attribution, dependency notices and source/build correspondence before a formal organizational release. No new Nadein commercial license is applied by this document.

For security concerns or licensing questions, contact [Nadein Systems](mailto:contact@nadein.systems).
