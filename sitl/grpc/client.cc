// The client side of PLT-COM-T02: one gRPC channel to the simulated
// automotivegradelinux.Radio endpoint, kept for the life of the process, as a
// native IVX component would keep it. Commands come on stdin, one per line;
// every response, error and stream end it RECEIVES is traced on stdout as one
// JSON line with its pid.
//
//   read <deadline_ms> [stall_ms]   GetFrequency with a deadline (and a stall asked of the endpoint)
//   set <hz> <deadline_ms>          SetFrequency
//   watch                           open GetStatusEvents (a stream) on a thread
//   quit
#include <grpcpp/grpcpp.h>

#include <unistd.h>

#include <chrono>
#include <cstdio>
#include <iostream>
#include <memory>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include "radio.grpc.pb.h"

namespace pb = automotivegradelinux;

namespace {

std::mutex out_mu;

uint64_t boottime_ns() {
    timespec ts{};
    clock_gettime(CLOCK_BOOTTIME, &ts);
    return uint64_t(ts.tv_sec) * 1000000000ull + uint64_t(ts.tv_nsec);
}

void trace(const std::string& event, const std::string& extra = "") {
    std::lock_guard<std::mutex> g(out_mu);
    std::printf("{\"t_ns\":%llu,\"pid\":%d,\"side\":\"client\",\"event\":\"%s\"%s%s}\n",
                (unsigned long long)boottime_ns(), (int)getpid(), event.c_str(),
                extra.empty() ? "" : ",", extra.c_str());
    std::fflush(stdout);
}

std::string status_fields(const grpc::Status& s, double elapsed_ms) {
    std::ostringstream o;
    o << "\"code\":" << int(s.error_code()) << ",\"elapsed_ms\":" << elapsed_ms;
    return o.str();
}

double since_ms(std::chrono::steady_clock::time_point t0) {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::fprintf(stderr, "usage: %s unix:<socket>\n", argv[0]);
        return 2;
    }
    // Reconnection is the channel's: a short, bounded backoff, so a restarted
    // endpoint is found again within about a second.
    grpc::ChannelArguments args;
    args.SetInt(GRPC_ARG_INITIAL_RECONNECT_BACKOFF_MS, 100);
    args.SetInt(GRPC_ARG_MIN_RECONNECT_BACKOFF_MS, 100);
    args.SetInt(GRPC_ARG_MAX_RECONNECT_BACKOFF_MS, 1000);
    auto channel = grpc::CreateCustomChannel(argv[1], grpc::InsecureChannelCredentials(), args);
    auto stub = pb::Radio::NewStub(channel);
    trace("channel", std::string("\"endpoint\":\"") + argv[1] + "\"");

    std::vector<std::thread> watchers;
    std::string line;
    while (std::getline(std::cin, line)) {
        std::istringstream in(line);
        std::string cmd;
        in >> cmd;
        if (cmd == "read") {
            int deadline_ms = 1000, stall_ms = 0;
            in >> deadline_ms >> stall_ms;
            grpc::ClientContext ctx;
            ctx.set_deadline(std::chrono::system_clock::now() + std::chrono::milliseconds(deadline_ms));
            if (stall_ms) ctx.AddMetadata("x-ivx-sim-stall-ms", std::to_string(stall_ms));
            pb::GetFrequencyResponse r;
            const auto t0 = std::chrono::steady_clock::now();
            const grpc::Status s = stub->GetFrequency(&ctx, pb::GetFrequencyRequest{}, &r);
            const double ms = since_ms(t0);
            std::ostringstream o;
            o << status_fields(s, ms) << ",\"deadline_ms\":" << deadline_ms;
            if (s.ok()) o << ",\"frequency\":" << r.frequency();
            trace(s.ok() ? "recv_GetFrequencyResponse" : "read_failed", o.str());
        } else if (cmd == "set") {
            unsigned hz = 0;
            int deadline_ms = 1000;
            in >> hz >> deadline_ms;
            grpc::ClientContext ctx;
            ctx.set_deadline(std::chrono::system_clock::now() + std::chrono::milliseconds(deadline_ms));
            pb::SetFrequencyRequest q;
            q.set_frequency(hz);
            pb::SetFrequencyResponse r;
            const auto t0 = std::chrono::steady_clock::now();
            const grpc::Status s = stub->SetFrequency(&ctx, q, &r);
            std::ostringstream o;
            o << status_fields(s, since_ms(t0));
            if (s.ok()) o << ",\"frequency\":" << r.frequency();
            trace(s.ok() ? "recv_SetFrequencyResponse" : "set_failed", o.str());
        } else if (cmd == "watch") {
            watchers.emplace_back([&stub] {
                grpc::ClientContext ctx;
                auto reader = stub->GetStatusEvents(&ctx, pb::StatusRequest{});
                pb::StatusResponse ev;
                const auto t0 = std::chrono::steady_clock::now();
                while (reader->Read(&ev)) {
                    std::ostringstream o;
                    o << "\"frequency\":" << ev.frequency().frequency();
                    trace("recv_StatusResponse", o.str());
                }
                trace("stream_ended", status_fields(reader->Finish(), since_ms(t0)));
            });
        } else if (cmd == "quit") {
            break;
        }
    }
    for (auto& t : watchers) t.detach();
    std::_Exit(0);
}
