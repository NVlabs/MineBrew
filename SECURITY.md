## Security

NVIDIA is dedicated to the security and trust of our software products and services, including all source code repositories managed through our organization.

If you need to report a security issue, please use the appropriate contact points outlined below. Please do not report security vulnerabilities through GitHub. If a potential security issue is inadvertently reported via a public issue or pull request, NVIDIA maintainers may limit public discussion and redirect the reporter to the appropriate private disclosure channels.

## Reporting Potential Security Vulnerability in an NVIDIA Product

To report a potential security vulnerability in any NVIDIA product:

- Web: [Security Vulnerability Submission Form](https://www.nvidia.com/object/submit-security-vulnerability.html)
- E-Mail: psirt@nvidia.com
  - We encourage you to use the following PGP key for secure email communication: [NVIDIA public PGP Key for communication](https://www.nvidia.com/en-us/security/pgp-key)
  - Please include the following information:
    - Product/Driver name and version/branch that contains the vulnerability
    - Type of vulnerability (code execution, denial of service, buffer overflow, etc.)
    - Instructions to reproduce the vulnerability
    - Proof-of-concept or exploit code
    - Potential impact of the vulnerability, including how an attacker could exploit the vulnerability

While NVIDIA currently does not have a bug bounty program, we do offer acknowledgement when an externally reported security issue is addressed under our coordinated vulnerability disclosure policy. Please visit our [Product Security Incident Response Team (PSIRT)](https://www.nvidia.com/en-us/security/psirt-policies/) policies page for more information.

## NVIDIA Product Security

For all security-related concerns, please visit NVIDIA's Product Security portal at https://www.nvidia.com/en-us/security

## Running MineBrew safely

MineBrew runs agents that execute shell commands, so how you deploy it matters. These are properties of the design, not vulnerabilities to report.

- **The container controls its host.** It runs with `--privileged` and the host Docker socket, which it needs to build task images and start a sandbox for every session. Run it on a machine you trust, with task images and agents you trust.
- **A sandbox is not a hard security boundary.** Sessions run in Apptainer or Docker sandboxes. That keeps tasks apart from each other; it does not contain a hostile task image.
- **MineBoard has no login.** Anyone who can reach it can read every session's conversation and delete runs. Publish its port on `127.0.0.1` only, as the [install command](docs/quickstart.md#install) does, and reach it from another machine through an SSH tunnel.
- **Keep secrets out of config and task files.** Pass them by name with `rollout.forward_env`. `mbrew train ... --dry-run` masks common credential fields by name, and nothing else.
