#pragma once
#include <cstdint>
#include <memory>

#include "lib/Shell_netgraph.hh"

namespace system_ivxapi {

// PLT-COM-T01's caller: one connected RemoteRef to the Radio, from the
// generated netgraph, for the read call and the ordered casts.
struct ShellState {
    std::unique_ptr<netgraph::RadioRef> radio;
    uint64_t next_request = 1000;
    // The tune sent and not yet answered, and the Radio generation it went to.
    uint64_t pending_request = 0;
    uint64_t pending_session = 0;
};

}  // namespace system_ivxapi
