# IVX integration boundaries

- Keep this repository focused on builds, source locks, integration fixtures and evidence. Product behavior belongs in the component repositories.
- Use the pinned Artheia model for interfaces, node declarations, routing and codec registration. Extend generated components at the handler and state hooks. Never overwrite owned hooks with generator force options.
- Keep the native path in C++ and generated C. Python is for host tooling, generators and independent tests. The standalone M0 executable must run without an interpreter, GUI, hardware or external services.
- Keep fixtures distinguishable from production services. Preserve the difference between request, acknowledgement and observed effect. Report simulated boundaries and outstanding verification explicitly.
- Run `scripts/ci sitl` after stack or build changes and `scripts/ci host` for integration regression coverage. Preserve source and contract locks unless a reviewed baseline change calls for an update.
