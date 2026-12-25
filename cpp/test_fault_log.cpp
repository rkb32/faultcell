// Unit test of fault_log.hpp. Needs no PLC and no Beckhoff files.
#include <cstdio>
#include "fault_log.hpp"

using namespace faultlog;

static int checks = 0, failed = 0;
#define CHECK(x) do { ++checks; if (!(x)) { ++failed; std::printf("FAIL line %d: %s\n", __LINE__, #x); } } while (0)

constexpr uint64_t T0 = 134000000000000000ULL, SEC = 10000000ULL;

static void both(Tracker& t, uint64_t at, int32_t state, int32_t first) {
    t.add(at, Signal::State, state);
    t.add(at, Signal::FirstOut, first);
}

int main() {
    {   // fault, stop, clear, restart
        Tracker t;
        both(t, T0, 6, 0);
        both(t, T0 + 1 * SEC, 8, 2);
        t.add(T0 + 2 * SEC, Signal::State, 9);
        t.add(T0 + 5 * SEC, Signal::FirstOut, 0);
        t.add(T0 + 5 * SEC, Signal::State, 1);
        for (auto [s, st] : {std::pair<int, int>{6, 2}, {7, 15}, {8, 4}}) t.add(T0 + s * SEC, Signal::State, st);
        t.flush();
        CHECK(t.take().empty());
        t.add(T0 + 31 * SEC, Signal::State, 6);
        t.flush();
        auto r = t.take();
        CHECK(r.size() == 1);
        CHECK(r.size() == 1 && r[0].fault == 2 && r[0].outcome == "RECOVERED");
        CHECK(r.size() == 1 && seconds(r[0].faultAt, r[0].stoppedAt) == "1.000");
        CHECK(r.size() == 1 && seconds(r[0].faultAt, r[0].executeAt) == "30.000");
    }
    {   // one timestamp, either order: the new nState must not be judged against the old nFirstOut
        Tracker t;
        both(t, T0, 6, 0);
        t.add(T0 + SEC, Signal::FirstOut, 1);      // EXECUTE still held from before
        t.add(T0 + SEC, Signal::State, 9);
        t.flush();
        t.finish("OPEN");
        auto r = t.take();
        CHECK(r.size() == 1 && r[0].outcome == "OPEN" && r[0].executeAt == 0);
        CHECK(r.size() == 1 && seconds(r[0].faultAt, r[0].stoppedAt) == "0.000");
    }
    {   // second fault after Clear, before EXECUTE: the first one is superseded
        Tracker t;
        both(t, T0, 6, 0);
        both(t, T0 + 1 * SEC, 9, 2);
        both(t, T0 + 2 * SEC, 2, 0);
        both(t, T0 + 3 * SEC, 9, 2);               // same code again is still a new fault
        both(t, T0 + 4 * SEC, 2, 0);
        both(t, T0 + 9 * SEC, 6, 0);
        t.flush();
        auto r = t.take();
        CHECK(r.size() == 2);
        CHECK(r.size() == 2 && r[0].outcome == "SUPERSEDED" && r[0].executeAt == 0);
        CHECK(r.size() == 2 && r[1].outcome == "RECOVERED" && seconds(r[1].faultAt, r[1].executeAt) == "6.000");
    }
    {   // fault already there at start: no invented times. Initial values may carry different timestamps
        Tracker t;
        t.add(T0, Signal::State, 9);
        t.add(T0 + 1, Signal::FirstOut, 3);
        t.flush();
        both(t, T0 + 2 * SEC, 6, 0);
        t.flush();
        auto r = t.take();
        CHECK(r.size() == 1 && r[0].fault == 3 && r[0].faultAt == 0);
        CHECK(r.size() == 1 && csv(r[0]).rfind("3,BREAKER,,,", 0) == 0);
    }
    {   // no fault, no row
        Tracker t;
        both(t, T0, 6, 0);
        both(t, T0 + SEC, 7, 0);
        both(t, T0 + 2 * SEC, 2, 0);
        t.finish("OPEN");
        CHECK(t.take().empty());
    }
    {   // text
        Row r{1, 116444736000000000ULL + 1234ULL * 10000, 0, 0, "LOST"};
        CHECK(csv(r) == "1,ESTOP,1970-01-01T00:00:01.234Z,,,,,LOST");
    }
    std::printf("%d checks, %d failed\n", checks, failed);
    return failed ? 1 : 0;
}
