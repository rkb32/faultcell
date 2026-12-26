// Turns samples of GVL.Hmi.nState and GVL.Hmi.nFirstOut into one record per fault. No ADS, no Windows.
#pragma once
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <string>
#include <vector>

namespace faultlog {

constexpr int32_t kExecute = 6, kAborted = 9;    // E_State in plc/types.st

enum class Signal { State, FirstOut };

// Times are PLC notification timestamps: 100 ns since 1601-01-01 UTC. 0 = not known or not reached.
struct Row {
    int32_t fault = 0;
    uint64_t faultAt = 0, stoppedAt = 0, executeAt = 0;
    std::string outcome;                         // RECOVERED, SUPERSEDED, OPEN, LOST
};

// Same rules as mes/recorder.py: a fault ends when nFirstOut is 0 and the machine is in EXECUTE again.
// Both tags are written in the same PLC cycle, so samples with one timestamp are applied together.
class Tracker {
public:
    void add(uint64_t time, Signal signal, int32_t value) {
        if (pending_ && time != time_) flush();
        pending_ = true;
        time_ = time;
        if (signal == Signal::State) { state_ = value; haveState_ = true; }
        else { first_ = value; haveFirst_ = true; }
    }

    // Apply the samples waiting for more with the same timestamp. Call when nothing new has arrived for a while.
    void flush() {
        if (!pending_ || !haveState_ || !haveFirst_) return;
        pending_ = false;
        if (!started_) {                         // a fault already there has no known start
            started_ = true;
            latched_ = first_;
            if (first_) open(0);
            return;
        }
        if (first_ != latched_) {
            latched_ = first_;
            if (first_) {                        // a new fault before the machine ran again
                if (isOpen_) close("SUPERSEDED");
                open(time_);
            }
        }
        if (!isOpen_) return;
        if (row_.faultAt && !row_.stoppedAt && state_ == kAborted) row_.stoppedAt = time_;
        if (first_ == 0 && state_ == kExecute) {
            row_.executeAt = time_;
            close("RECOVERED");
        }
    }

    // End of watching: whatever is still open gets written with this outcome.
    void finish(const char* outcome) {
        flush();
        if (isOpen_) close(outcome);
    }

    std::vector<Row> take() {
        std::vector<Row> out;
        out.swap(done_);
        return out;
    }

private:
    void open(uint64_t at) {
        row_ = Row{};
        row_.fault = first_;
        row_.faultAt = at;
        isOpen_ = true;
    }
    void close(const char* outcome) {
        row_.outcome = outcome;
        done_.push_back(row_);
        isOpen_ = false;
    }

    uint64_t time_ = 0;
    int32_t state_ = 0, first_ = 0, latched_ = 0;
    bool pending_ = false, haveState_ = false, haveFirst_ = false, started_ = false, isOpen_ = false;
    Row row_;
    std::vector<Row> done_;
};

inline const char* faultName(int32_t f) {
    static const char* const names[] = {"NONE", "ESTOP", "GATE", "BREAKER", "FOLLOWING", "OVERTRAVEL", "HOME_FAILED",
        "SAFETY_RELAY", "ROBOT_FAULT", "ROBOT_TIMEOUT", "PART_DROPPED", "VISION_TIMEOUT", "VISION_NO_READ",
        "ROBOT_NOT_AT_HOME", "DRIVE_FAULT"};
    return f >= 0 && f <= 14 ? names[f] : "UNKNOWN";
}

// 2026-12-25T10:00:00.000Z, empty for 0
inline std::string utc(uint64_t t) {
    if (!t) return "";
    const uint64_t ms = t / 10000 - 11644473600000ULL;
    const std::time_t s = static_cast<std::time_t>(ms / 1000);
    char date[32], out[40];
    std::strftime(date, sizeof date, "%Y-%m-%dT%H:%M:%S", std::gmtime(&s));
    std::snprintf(out, sizeof out, "%s.%03uZ", date, static_cast<unsigned>(ms % 1000));
    return out;
}

inline std::string seconds(uint64_t from, uint64_t to) {
    if (!from || !to) return "";
    char out[32];
    std::snprintf(out, sizeof out, "%.3f", (to - from) / 1e7);
    return out;
}

constexpr const char* kCsvHeader =
    "fault_code,fault_name,fault_utc,stopped_utc,execute_utc,stop_s,recovery_s,outcome";

inline std::string csv(const Row& r) {
    return std::to_string(r.fault) + ',' + faultName(r.fault) + ',' + utc(r.faultAt) + ',' + utc(r.stoppedAt) + ',' +
           utc(r.executeAt) + ',' + seconds(r.faultAt, r.stoppedAt) + ',' + seconds(r.faultAt, r.executeAt) + ',' +
           r.outcome;
}

}  // namespace faultlog
