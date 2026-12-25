# Test station interface and LabVIEW plan

**No VI has been built or tested. LabVIEW is not installed here.** The Python client in `station.py` stands in for it.
The message format below is tested with that client. The VI plan is a design, written from memory of LabVIEW's
built-in functions, so check names and terminals in Context Help first.

## Connection

- TCP, default `127.0.0.1:5025`. Start the server with `python station.py mes.db reports`.
- One JSON object per line, UTF-8, at most 65536 bytes. The client may end a line with LF or CRLF. The server always sends CRLF.
- Send one request, then wait for its reply. `id` is a counter chosen by the client and comes back unchanged.
- The server drops a client that is silent for 5 minutes.
- There is no login or encryption. Keep it on the station PC, or behind a firewall on the machine network.

## Messages

| Request | Reply when `ok` is true |
|---|---|
| `{"id":1,"cmd":"HELLO"}` | `{"id":1,"ok":true,"station":"faultcell test station","protocol":1}` |
| `{"id":2,"cmd":"BEGIN","serial":"FC-001-0000012","operator":"OP-001","stop_on_fail":true}` | `{"id":2,"ok":true,"run":7,"attempt":1,"spec":1,"steps":[{"step":1,"name":"insulation","unit":"MOhm","low":100.0,"high":null}, ...]}` |
| `{"id":3,"cmd":"RESULT","run":7,"step":1,"value":512.4}` | `{"id":3,"ok":true,"step":1,"passed":true,"next":2}` |
| `{"id":4,"cmd":"FINISH","run":7}` | `{"id":4,"ok":true,"result":"PASS","report":"FC-001-0000012.json"}` |
| `{"id":5,"cmd":"ABORT","run":7,"reason":"cable"}` | `{"id":5,"ok":true,"result":"ABORTED","report":"FC-001-0000012.json"}` |
| `{"id":6,"cmd":"REPORT","serial":"FC-001-0000012"}` | every attempt with values, limits and verdicts |

`operator` and `stop_on_fail` are optional. A limit of `null` means there is no limit on that side.
`next` is `null` when the sequence is over: send `FINISH`.
If the instrument gives no value, send `"value":null`. It is stored as a fail. `NaN` and `Infinity` are treated the same way.

Refusal: `{"id":3,"ok":false,"error":"WRONG_STEP","text":"expected 1"}`

| Error | Meaning |
|---|---|
| `UNKNOWN_SERIAL`, `NOT_TESTABLE`, `NO_SPEC`, `UNKNOWN_OPERATOR` | the part or operator cannot be used |
| `ALREADY_PASSED`, `NO_RETEST_LEFT` | the retest rule says no |
| `WRONG_STEP`, `STEP_ALREADY_DONE`, `STOPPED_ON_FAIL`, `RUN_CLOSED`, `INCOMPLETE`, `UNKNOWN_RUN` | the sequence is out of step |
| `BAD_MESSAGE`, `MISSING_FIELD`, `BAD_VALUE`, `BAD_SERIAL`, `TOO_LONG`, `UNKNOWN_COMMAND` | the client has a defect |
| `SERVER_ERROR` | the station has a defect or the disk is full. Do not pass the part |

Rules the client can rely on:

- Only `"result":"PASS"` in the reply to `FINISH` is a pass. No reply, an error or a lost connection is not a pass.
- If a reply was lost, send the same `RESULT` or `FINISH` again. It is not counted twice.
- `BEGIN` closes a run of the same part that was left open and marks it `ABORTED`. An aborted run does not use up a retest.
- The server decides pass or fail. The VI only measures and displays, so the limits exist in one place.

## VI plan

`Station Main.vi`: a queued state machine in a While Loop. A type definition enum holds the states. Shift registers carry the
error cluster, a state cluster (connection ID, message counter, run, steps, step index, serial) and the next state.

| State | What it does | Next |
|---|---|---|
| Connect | TCP Open Connection (timeout 5000 ms), then `HELLO`. Check `protocol` = 1 | Wait Serial, or Error |
| Wait Serial | Event Structure: serial from the scanner, Stop button | Begin, or Shutdown |
| Begin | `BEGIN`. Fill a table with steps, units and limits | Measure. Show the text and go to Wait Serial if refused |
| Measure | Case Structure on the step name: one subVI per instrument, each with its own timeout | Send Result |
| Send Result | `RESULT`. Colour the table row from `passed` | Measure if `next` is a number, Finish if `null` |
| Finish | `FINISH`. Show PASS or FAIL large, only from this reply | Wait Serial |
| Error | Show the error, output "not passed", close the connection, wait 2 s | Connect |
| Shutdown | `ABORT` if a run is open, TCP Close Connection, simple error report | end |

`Ask.vi` (the only subVI that touches the network; non-reentrant, so two calls cannot mix their replies):

1. Bundle By Name: the request cluster with `id` = counter + 1.
2. Flatten To JSON. Append a carriage return and line feed with Concatenate Strings.
3. TCP Write, timeout 5000 ms.
4. TCP Read, mode **CRLF**, bytes to read 65536, timeout 5000 ms.
5. Unflatten From JSON with path `ok`, then `id`. If `id` differs from the request, make an error with Error Cluster From Error Code.
6. If `ok` is false, read `error` and `text` and return them in a refusal cluster, not on the error wire.
   A refusal is a normal answer. The error wire is only for a broken connection or a broken message.

`Measure <name>.vi`: error in, open or reuse the instrument session, configure, trigger, read with timeout, error out.
On an instrument error it returns `value = null` for that step and logs the source.

Error wiring:

- One error wire runs through every subVI, left to right, so a failed call skips the later ones.
- Merge Errors joins parallel branches. Errors 56 (timeout), 62 and 66 (connection closed) lead to the Error state.
- Cleanup (Shutdown) runs even when an error is present: its TCP Close Connection is not inside a "no error" case.

JSON points to check in LabVIEW first: cluster labels must match the field names exactly, including case. `low`, `high`, `next`
and `value` can be `null`, which a numeric control cannot hold, so read them as text first and convert afterwards.

## Acceptance test for a finished VI

Run these against `station.py`, then compare with the database: a good part; each limit just outside; a value exactly on a
limit; instrument unplugged; server stopped in the middle of a run; network cable pulled before `FINISH`; a part that already passed;
a third attempt after two fails. A pass may appear only in the first and third case.
