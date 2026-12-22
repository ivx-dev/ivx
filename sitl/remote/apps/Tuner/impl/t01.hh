// PLT-COM-T01 evidence helpers, shared by both processes' handlers.
#pragma once
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <string>
#include <unistd.h>

#include "MachineInstance.hh"
#include "NodeRef.hh"

namespace ivx_t01 {
// A peer on THIS machine: the generated route's instance plus the machine's
// (the supervisor shifts its children by THEIA_MACHINE_INSTANCE; the
// generated route does not, so an isolated stack would reach stack 0).
// PLT-COM-T04's fault injection: a TuneStep of this many detents kills the
// Radio after it has received the request and before it answers.
constexpr int kCrashAfterDispatch = 5;

inline uint32_t here(uint32_t compiled_instance) {
    return compiled_instance + ::theia::runtime::machine_instance_offset();
}

inline uint64_t boottime_ns() {
    timespec t{};
    clock_gettime(CLOCK_BOOTTIME, &t);
    return uint64_t(t.tv_sec) * 1000000000u + uint64_t(t.tv_nsec);
}

// One JSON line per event, written by the process the event happened in,
// appended to $THEIA_ROOT_DIR/ivx-t01.jsonl (one write per line, O_APPEND).
inline void trace(const char* node, const char* event, const char* fmt = "", ...) {
    char extra[512] = "";
    if (fmt && *fmt) {
        va_list ap;
        va_start(ap, fmt);
        std::vsnprintf(extra, sizeof extra, fmt, ap);
        va_end(ap);
    }
    char line[768];
    const int n = std::snprintf(line, sizeof line,
        "{\"t_ns\":%llu,\"pid\":%d,\"node\":\"%s\",\"event\":\"%s\"%s%s}\n",
        (unsigned long long)boottime_ns(), (int)getpid(), node, event, *extra ? "," : "", extra);
    const char* dir = std::getenv("THEIA_ROOT_DIR");
    const std::string path = std::string(dir ? dir : ".") + "/ivx-t01.jsonl";
    if (FILE* f = std::fopen(path.c_str(), "a")) {
        std::fwrite(line, 1, n, f);
        std::fclose(f);
    }
}
}  // namespace ivx_t01
