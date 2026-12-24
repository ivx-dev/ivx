// IVX's side of a value that Theia's PER keeps (IVX-PLT-002 §5, PLT-COM-T07): what a reader of permissions or mappings may
// use of PER's answers, and when it has nothing. No Theia in here: the caller gives the answers of GetConfig, PutConfig and
// the ConfigUpdated it was sent (Theia system/services/per/package.art), and asks value() each time it decides.
//
//   "permissions and mappings must not silently adopt volatile settings"
//   "Treat ConfigUpdated as invalidation, not a revision-bearing update; after gaps/restart obtain a fresh typed snapshot
//    and verify revision where supported, otherwise block revision-sensitive use until verified"
//   "a reader of permissions or mappings fails closed on any status but 0 and on a call without a reply; a write that timed
//    out is read back before it is repeated"
//   "a subscriber of ours repeats its subscription periodically and after a status 4"
#pragma once

#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <utility>

namespace ivx::config {

// "Each configuration class declares writer, schema, data revision checks, and unavailable-storage policy."
enum class WhenAway {
    Closed,      // permissions, mappings: no value while the store has not answered for it
    LastProven,  // what may stay as it was: the last value that was read whole
};
struct Class {
    std::string key;     // PER's target_node
    std::string writer;  // the one node that writes it
    std::string schema;  // the digest its bytes are encoded under
    WhenAway away = WhenAway::Closed;
    uint64_t subscribeEveryMs = 30000;
};

struct Snapshot {  // GetConfig's answer
    uint32_t status = 0;
    uint64_t revision = 0;  // 0: never written
    std::string schema, bytes;
};
struct Reply {  // PutConfig's answer
    uint32_t status = 0;
    uint64_t revision = 0;
};
constexpr uint32_t Answered = 0, Conflict = 1, StoreAway = 4;

enum class State {
    Unread,   // not asked yet, or something has changed since: ask
    Proven,   // read whole, at a revision, in our schema
    Absent,   // the store answered: never written
    Away,     // no answer, or the store is not there
    Foreign,  // another schema, or bytes that the class refuses
    Rewound,  // an older revision than one already seen: a store that has lost what it had
};

class Kept {
public:
    using Fits = std::function<bool(const std::string& bytes)>;
    Kept(Class what, Fits fits) : what_(std::move(what)), fits_(std::move(fits)) {}

    // An answer to GetConfig; none: the call had no reply in its time.
    void read(const std::optional<Snapshot>& s) {
        if (!s || s->status != Answered) return away();
        if (s->revision < seen_) {  // stays so until accept(): a person's or the writer's word, never this reader's
            state_ = State::Rewound;
            proven_.reset();
            return;
        }
        seen_ = s->revision;
        if (!s->revision) return put(State::Absent, std::nullopt);
        if (s->schema != what_.schema || !fits_ || !fits_(s->bytes)) return put(State::Foreign, std::nullopt);
        put(State::Proven, s->bytes);
    }
    // ConfigUpdated, whatever it carries; PER or this process was started again.
    void changed() {
        if (state_ != State::Rewound) state_ = State::Unread;
        subscribed_ = false;
    }
    // A store that begins anew is taken as it is: only when the writer has written it again on purpose.
    void accept() {
        seen_ = 0;
        state_ = State::Unread;
    }

    // What may be used now; none is "refused" for a permission and "no such mapping" for a mapping.
    const std::string* value() const {
        const bool stands = state_ == State::Proven || (what_.away == WhenAway::LastProven && (state_ == State::Away || state_ == State::Unread));
        return stands && proven_ ? &*proven_ : nullptr;
    }
    State state() const { return state_; }
    uint64_t revision() const { return seen_; }  // expect_rev of the next write

    // The writer's side. Nothing is adopted by a write: the value is there when it has been read back.
    enum class Write { Refused, ReadBack };
    Write written(const std::optional<Reply>& r) {
        if (r && r->status == StoreAway) return away(), Write::Refused;
        if (r && r->status != Answered && r->status != Conflict) return Write::Refused;
        changed();  // done, lost to another, or not known: the store says which
        return Write::ReadBack;
    }

    // PER keeps no subscription over its own restart and tells nobody: ask again now and then.
    bool subscribe(uint64_t nowMs) const { return !subscribed_ || nowMs - at_ >= what_.subscribeEveryMs; }
    void subscribed(const std::optional<Reply>& r, uint64_t nowMs) {
        subscribed_ = r && r->status == Answered;
        at_ = nowMs;
    }

private:
    void away() {
        if (state_ != State::Rewound) state_ = State::Away;
        subscribed_ = false;
    }
    void put(State s, std::optional<std::string> v) {
        state_ = s;
        proven_ = std::move(v);
    }

    const Class what_;
    const Fits fits_;
    State state_ = State::Unread;
    std::optional<std::string> proven_;
    uint64_t seen_ = 0, at_ = 0;
    bool subscribed_ = false;
};

}  // namespace ivx::config
