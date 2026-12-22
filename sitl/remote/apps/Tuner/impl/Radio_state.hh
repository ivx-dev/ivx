#pragma once
#include <cstdint>
#include <memory>

#include "lib/Radio_netgraph.hh"

namespace system_ivxapi {

// PLT-COM-T01's provider: a tuner of its own; its session is its pid, so a
// restarted Radio is a new generation and fences requests made for the old one.
struct RadioState {
    uint64_t session = 0;
    uint64_t revision = 30;
    uint32_t hz = 101100000;
    uint64_t evidence = 0;
    std::unique_ptr<netgraph::ShellRef> shell;  // one ordered connection back
};

}  // namespace system_ivxapi
