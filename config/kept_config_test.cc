// PLT-COM-T07, IVX's half: "PER configuration fault test: unavailable etcd at boot, volatile write not durable, restart and
// verified resynchronization; fail closed for permissions and mappings." The answers are given by hand here; sitl/per gives
// this same class the answers of the real PER with a real etcd (config/replay.cc).
#include "KeptConfig.h"

#include <cstdio>

using namespace ivx::config;

#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d %s\n", __func__, __LINE__, #c); return 1; } } while (false)

static Kept permission(WhenAway w = WhenAway::Closed) {
    return {{"ivx_permissions", "capability_gateway", "d1", w}, [](const std::string& b) { return b == "allow" || b == "deny"; }};
}
static Snapshot at(uint64_t revision, const char* bytes, const char* schema = "d1") { return {Answered, revision, schema, bytes}; }

static int unavailableAtBoot() {
    Kept k = permission();
    CHECK(!k.value());                                  // nothing asked yet
    k.read(Snapshot{StoreAway, 0, "", ""});
    CHECK(!k.value() && k.state() == State::Away);      // not Absent: "away" is not "never written"
    k.read(std::nullopt);
    CHECK(!k.value() && k.state() == State::Away);
    k.read(Snapshot{StoreAway, 9, "d1", "allow"});      // "the rest says nothing"
    CHECK(!k.value());
    k.read(Snapshot{3, 9, "d1", "allow"});              // any status but 0
    CHECK(!k.value());
    k.read(Snapshot{Answered, 0, "", ""});
    CHECK(!k.value() && k.state() == State::Absent);
    k.read(at(5, "allow"));
    CHECK(k.value() && *k.value() == "allow");
    std::puts("PASS PLT-COM-T07 unavailable etcd at boot: closed, until the store has answered");
    return 0;
}

static int awayAfterwards() {
    Kept k = permission(), mild = permission(WhenAway::LastProven);
    for (Kept* one : {&k, &mild}) one->read(at(5, "allow")), one->read(std::nullopt);
    CHECK(!k.value() && mild.value() && *mild.value() == "allow");
    k.read(at(5, "allow"));
    CHECK(k.value());
    k.read(at(6, "allow", "d2"));
    CHECK(!k.value() && k.state() == State::Foreign);   // another schema
    k.read(at(7, "all"));
    CHECK(!k.value() && k.state() == State::Foreign);   // bytes the class refuses
    mild.read(at(7, "all"));
    CHECK(!mild.value());                               // and the last one is not kept in its place
    std::puts("PASS PLT-COM-T07 fail closed for permissions and mappings: away later, a foreign schema, bytes that do not fit");
    return 0;
}

static int volatileWrite() {
    Kept k = permission();
    k.read(at(5, "deny"));
    CHECK(k.written(Reply{Answered, 6}) == Kept::Write::ReadBack && !k.value());  // accepted is not adopted
    k.read(at(6, "allow"));
    CHECK(k.value() && *k.value() == "allow" && k.revision() == 6);
    // PER lost it with its process: the store is behind what this reader has seen.
    k.changed();
    k.read(at(5, "allow"));
    CHECK(!k.value() && k.state() == State::Rewound);
    k.read(std::nullopt), k.changed(), k.read(at(5, "allow"));
    CHECK(!k.value());                                  // and stays so
    k.read(Snapshot{Answered, 0, "", ""});
    CHECK(!k.value() && k.state() == State::Rewound);
    k.accept();
    k.read(at(2, "deny"));
    CHECK(k.value() && *k.value() == "deny");
    CHECK(k.written(Reply{StoreAway, 0}) == Kept::Write::Refused && !k.value());
    CHECK(k.written(std::nullopt) == Kept::Write::ReadBack);          // timed out: read back before it is repeated
    CHECK(k.written(Reply{Conflict, 0}) == Kept::Write::ReadBack && k.written(Reply{2, 0}) == Kept::Write::Refused);
    std::puts("PASS PLT-COM-T07 volatile write not durable: nothing adopted before it is read back, nothing after it was lost");
    return 0;
}

static int restartAndResync() {
    Kept k = permission();
    CHECK(k.subscribe(0));
    k.subscribed(Reply{Answered, 0}, 0);
    k.read(at(5, "allow"));
    CHECK(!k.subscribe(29999) && k.subscribe(30000));   // PER may have been started again: nobody says so
    k.subscribed(Reply{Answered, 0}, 30000);
    k.changed();                                        // ConfigUpdated: an invalidation, no value
    CHECK(!k.value() && k.state() == State::Unread && k.subscribe(30001));
    k.read(at(8, "deny"));
    CHECK(k.value() && *k.value() == "deny");
    k.subscribed(Reply{Answered, 0}, 40000);
    k.read(Snapshot{StoreAway, 0, "", ""});
    CHECK(k.subscribe(40001));                          // "and after a status 4"
    k.subscribed(Reply{StoreAway, 0}, 40002);
    CHECK(k.subscribe(40003));
    std::puts("PASS PLT-COM-T07 restart and verified resynchronization: closed from the change until the fresh snapshot");
    return 0;
}

int main() { return unavailableAtBoot() || awayAfterwards() || volatileWrite() || restartAndResync(); }
