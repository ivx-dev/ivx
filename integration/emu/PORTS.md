# Ports on Pascal

One table, so the emulator rigs never collide with each other or with the shared emulator. All of these are bound
on 127.0.0.1 only.

| Port | Who |
|---|---|
| 2222 | the shared `ivxemu.service` VM's ssh (never touched by the rig) |
| 2232 | `ivx`'s own headless instance (s-7f499522 step 4) |
| 4011, 4012, 4013 | `ivxemu.service`: the two dials and the FlexRay gateway stand-in (listening) |
| 14014, 15555, 17700 | `ivxemu.service`'s forwards (Theia com, KUKSA Databroker) |
| 50070, 50071 | `ivxemu.service`'s gRPC control and its console |
| none | a guest of `./demo`, but for its ssh (`IVXEMU_DEMO_PORT`, 2272 without it): its screen, its monitors, its gateway and its window's control service are socket files in its run directory |
| **2240+N** | **the rig, slot N (0–7): the guest's ssh** |
| **4090+N** | **the rig, slot N: the gateway link's socket**. QEMU's chardev is a client with reconnect and nothing listens here, so a rig's VM never reaches the shared service's gateway |

Each run takes a slot. It holds a lock in `$XDG_RUNTIME_DIR/ivx-sitl/slots/slot-N.lock` for the whole run, and takes
the slot only if both of its ports are free. The rig's VM gets no other forwards and no dials.
