# Contributing

Run the unit suite and Ruff before proposing changes. Add tests for changed access boundaries and failure handling.
Keep destructive operations outside the diagnostic path. Never embed Wi-Fi passwords, API keys, target identifiers, or private keys.
Use synthetic fixtures. Clearly label simulated tests and untested hardware paths.

UI changes must support keyboard navigation and narrow screens. Render remote output as plain text.
Any installation adapter needs a separate review of machine identity, disk identity, consent, and recovery behavior.

Original contributions are accepted under the MIT license. Keep dependency license notices intact.
