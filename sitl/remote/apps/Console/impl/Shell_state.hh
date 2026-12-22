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
};

}  // namespace system_ivxapi
