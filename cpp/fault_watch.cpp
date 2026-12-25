// Watches GVL.Hmi.nState and GVL.Hmi.nFirstOut with ADS device notifications and appends one CSV row per fault.
// Reads only: no PLC variable is written. TcAdsDll.dll is loaded at run time, so no import library is needed.
#include <windows.h>
#include <TcAdsAPI.h>

#include <atomic>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <mutex>

#include "fault_log.hpp"

namespace {

#define ADS_FUNCTIONS(X) \
    X(AdsPortOpenEx) X(AdsPortCloseEx) X(AdsGetLocalAddressEx) X(AdsSyncReadStateReqEx) X(AdsSyncReadWriteReqEx2) \
    X(AdsSyncWriteReqEx) X(AdsSyncAddDeviceNotificationReqEx) X(AdsSyncDelDeviceNotificationReqEx)

struct Ads {
#define DECLARE(f) decltype(&::f) f = nullptr;
    ADS_FUNCTIONS(DECLARE)
#undef DECLARE
    bool load() {
        HMODULE dll = LoadLibraryA("TcAdsDll.dll");
        if (!dll) return false;
        bool ok = true;
#define RESOLVE(f) f = reinterpret_cast<decltype(f)>(reinterpret_cast<void*>(GetProcAddress(dll, #f))); ok = ok && f;
        ADS_FUNCTIONS(RESOLVE)
#undef RESOLVE
        return ok;
    }
};

struct Sample { uint64_t time; faultlog::Signal signal; int32_t value; };

std::mutex lock;
std::vector<Sample> inbox;
std::atomic<bool> stopping{false}, finished{false};

// Runs on a thread of the ADS DLL: only copy the sample out
void __stdcall onSample(ADS_CONST AmsAddr*, AdsNotificationHeader* n, ads_ui32 user) {
    int32_t value;
    if (n->cbSampleSize != sizeof value) return;
    std::memcpy(&value, n->data, sizeof value);
    std::lock_guard<std::mutex> g(lock);
    inbox.push_back({static_cast<uint64_t>(n->nTimeStamp), static_cast<faultlog::Signal>(user), value});
}

BOOL WINAPI onConsole(DWORD) {
    stopping = true;
    for (int i = 0; i < 100 && !finished; ++i) Sleep(50);    // Windows ends the process when this returns
    return TRUE;
}

struct Watch { const char* name; faultlog::Signal signal; ads_ui32 handle; ads_ui32 note; bool noted; };

}  // namespace

int main(int argc, char** argv) {
    std::string path = "faults.csv";
    int runSeconds = 0;
    bool verbose = false;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--out" && i + 1 < argc) path = argv[++i];
        else if (a == "--seconds" && i + 1 < argc) runSeconds = std::atoi(argv[++i]);
        else if (a == "--verbose") verbose = true;
        else { std::cerr << "usage: fault_watch [--out faults.csv] [--seconds N] [--verbose]\n"; return 2; }
    }

    Ads ads;
    if (!ads.load()) { std::cerr << "cannot load TcAdsDll.dll\n"; return 1; }

    std::ofstream out(path, std::ios::app);
    if (!out) { std::cerr << "cannot open " << path << "\n"; return 1; }
    out.seekp(0, std::ios::end);
    if (out.tellp() == std::streampos(0)) out << faultlog::kCsvHeader << std::endl;

    const long port = ads.AdsPortOpenEx();
    if (!port) { std::cerr << "cannot open an ADS port\n"; return 1; }
    AmsAddr plc{};
    long err = ads.AdsGetLocalAddressEx(port, &plc);
    plc.port = 851;

    Watch watches[] = {{"GVL.Hmi.nState", faultlog::Signal::State, 0, 0, false},
                       {"GVL.Hmi.nFirstOut", faultlog::Signal::FirstOut, 0, 0, false}};

    AdsNotificationAttrib attrib{};
    attrib.cbLength = sizeof(int32_t);
    attrib.nTransMode = ADSTRANS_SERVERONCHA;
    attrib.nMaxDelay = 0;
    attrib.nCycleTime = 100000;    // 100 ns units: checked every 10 ms, the PLC task cycle

    for (Watch& w : watches) {
        if (err) break;
        ads_ui32 got = 0;
        err = ads.AdsSyncReadWriteReqEx2(port, &plc, ADSIGRP_SYM_HNDBYNAME, 0, sizeof w.handle, &w.handle,
            static_cast<ads_ui32>(std::strlen(w.name) + 1), const_cast<char*>(w.name), &got);
        if (err) { std::cerr << w.name << ": no handle\n"; break; }
        err = ads.AdsSyncAddDeviceNotificationReqEx(port, &plc, ADSIGRP_SYM_VALBYHND, w.handle, &attrib, onSample,
            static_cast<ads_ui32>(w.signal), &w.note);
        w.noted = !err;
    }

    int status = 0;
    if (err) {
        std::cerr << "ADS error " << err << " (is the PLC running on port 851?)\n";
        status = 1;
    } else {
        SetConsoleCtrlHandler(onConsole, TRUE);
        std::cout << "watching, writing to " << path << std::endl;
    }

    faultlog::Tracker tracker;
    auto write = [&] {
        for (const faultlog::Row& r : tracker.take()) {
            out << faultlog::csv(r) << std::endl;
            std::cout << faultlog::csv(r) << std::endl;
        }
    };

    const ULONGLONG start = GetTickCount64();
    ULONGLONG lastSample = start, lastCheck = start;
    while (!status && !stopping && !(runSeconds > 0 && GetTickCount64() - start >= 1000ULL * runSeconds)) {
        Sleep(20);
        std::vector<Sample> batch;
        { std::lock_guard<std::mutex> g(lock); batch.swap(inbox); }
        const ULONGLONG now = GetTickCount64();
        for (const Sample& s : batch) {
            if (verbose)
                std::cout << faultlog::utc(s.time) << (s.signal == faultlog::Signal::State ? " nState=" : " nFirstOut=")
                          << s.value << std::endl;
            tracker.add(s.time, s.signal, s.value);
            lastSample = now;
        }
        if (now - lastSample >= 200) tracker.flush();
        write();
        if (now - lastCheck >= 1000) {    // notifications just go quiet when the PLC stops, so ask
            lastCheck = now;
            ads_ui16 state = 0, device = 0;
            const long e = ads.AdsSyncReadStateReqEx(port, &plc, &state, &device);
            if (e || state != ADSSTATE_RUN) {
                std::cerr << "PLC lost (ADS error " << e << ", state " << state << ")\n";
                status = 1;
            }
        }
    }

    for (Watch& w : watches) {
        if (w.noted) ads.AdsSyncDelDeviceNotificationReqEx(port, &plc, w.note);
        if (w.handle) ads.AdsSyncWriteReqEx(port, &plc, ADSIGRP_SYM_RELEASEHND, 0, sizeof w.handle, &w.handle);
    }
    ads.AdsPortCloseEx(port);
    for (const Sample& s : inbox) tracker.add(s.time, s.signal, s.value);    // the callbacks have stopped
    tracker.finish(status ? "LOST" : "OPEN");
    write();
    finished = true;
    return status;
}
