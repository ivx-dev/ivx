# PLT-COM-T05: the SOME/IP and ara::com dependency audit

`scripts/ci audit` (it runs `scripts/audit-com`, after `scripts/ci remote` and `grpc`, which build what it reads)
answers one question for the M0 candidate: do its direct and transitive dependencies include SOME/IP or ara::com?
It is the audit only. That no unauthorised command, capture or vehicle write happens is shown by the negative tests
(`sitl/native` S01 to S08 and the contract profiles), separately
([IVX-PLT-002 §6](https://github.com/ivx-dev/ivx-docs/blob/main/design/IVX-PLT/IVX_Communication_and_Process_Deployment_v0.1.md#6-build-deployment-and-m0-acceptance)).

[com_deps.py](com_deps.py) looks at four sides and writes `reports/audit/t05.json`:

- **Sources:** every tracked code and build file of ivx and of the locked ivx-hmi, ivx-docs (its interface profiles),
  Theia, Artheia and rf-theia, against `some/?ip`, `vsomeip`, `commonapi`, `ara::com`. Markdown is left out: the
  design documents discuss SOME/IP. Every match is either explained by a rule in the script, which says what it is,
  or is a problem. Today's matches are Theia's own com Functional Cluster (its TIPC to gRPC bridge, whose C++
  namespace is `ara::com`), comments that compare with ara::com, and Artheia's deployment model, which names
  `someip` as a binding option that no generator implements.
- **Bazel:** every label of `deps(//...)` in ivx. Neither a SOME/IP or CommonAPI package nor Theia's com service is
  in it. What Bazel cannot load is listed (today protobuf's own Python package, which asks for a `@system_python`
  this module does not have).
- **Binaries:** the rig's console, tuner and supervisor, the T02 client, and the native stack and scenarios (which
  `scripts/audit-com` builds): their shared-library closure (`ldd`, or the ELF's NEEDED list for a binary built for
  the AGL SDK's loader) and their dynamic symbols. Each is one the audit must read: a missing one is a problem
  ("run scripts/ci remote and grpc first"), never a smaller audit.
- **Bindings:** every `binding` of the generated deployment: all `tipc`.


[com_deps_test.py](com_deps_test.py) then checks the audit itself: the same inputs pass, and copies broken one way
each fail for the right reason (the T02 client missing, a SOME/IP package in the workflow's apt line, a SOME/IP
package in Bazel's closure, a `someip` binding in the deployment).

The image is not audited here: images are outside M0.
