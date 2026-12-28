# config: what Theia's PER keeps for IVX, and when it may be used

What is set for each kind of board is in [platforms](platforms/README.md).

`KeptConfig.h` is IVX's side of a value in PER (IVX-PLT-002 §5, PLT-COM-T07): a class of configuration declares its key,
its writer, its schema, how often its subscription is repeated and what holds while the store is away. It is given PER's
answers as they come, and `value()` is what may be used now.

| What came | A permission or a mapping has |
|---|---|
| nothing yet; no reply in its time; any status but 0 | nothing |
| answered, never written | nothing, and it is told apart from the row above (`Absent`) |
| another schema, or bytes that the class refuses | nothing |
| `ConfigUpdated`, a restart of either side, a write of one's own that was accepted | nothing, until a fresh `GetConfig` |
| an older revision than one already seen: a store that has lost what it had | nothing, until the writer has written again (`accept`) |
| a snapshot of status 0, in the schema, that fits | its bytes |

A class that may stay as it was (`WhenAway::LastProven`) keeps the last value through the first and the fourth row.

**Nothing in the car uses it yet:** no permission and no mapping is kept in PER; the capability gateway's are in the image.
**What it cannot see:** PER on its in-memory store answers as a real one does (Theia `package.art` has no word for it), so a
write that will be lost is seen only when it has been: as `Rewound`, by a reader that has seen it. A reader started after
the loss sees `Absent`, and is closed all the same.

    scripts/bazel test --lockfile_mode=error //config:kept_config_test
    python3 config/mutate.py     # each rule reverted must fail it
    scripts/ci per               # the same reader on the answers of the locked Theia's per with a real etcd
