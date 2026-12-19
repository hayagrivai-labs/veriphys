# Security policy

VeriPhys 0.1.0 does not execute arbitrary user-provided source code. The current demonstration calls a fixed in-package ODE benchmark.

Future versions that run candidate scientific code must use an isolated, resource-limited worker process/container, apply time and memory limits, restrict network access by default, validate file paths, and require explicit user opt-in. Never run an untrusted research repository on a developer workstation with ambient credentials.

Please report security issues privately to the maintainers rather than publishing an exploit before a fix is available. A security contact address will be added before the first public release; until then, use GitHub's private vulnerability reporting if enabled for the repository.
