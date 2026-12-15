#!/usr/bin/env python3
"""Revocation order vectors for draft-thaha-scitt-agent-execution-evidence-04.

Run: uv run --with cbor2 --with pynacl python test_revocation_order.py
Writes revocation-order/<case>.cbor (the Bundle), <case>.lookup.cbor (a
revocation the verifier finds on the TS itself, where the case has one) and
revocation-order/cases.json.

Built on the vectors at a457dec (branch vectors-04) and test_bundle.py,
unchanged. A revocation names the Agent Credential by its statement digest,
the SHA-256 of the Signed Statement as registered (-04). Each case records
two results:

  result_03  what test_bundle.verify() returns today
  proposed   what the rule proposed below returns, for the authors to settle

Proposed rule, a candidate for -04, not -03 behavior:
  1. The TS registration time of an administrative closure (reason 5) is its
     effective boundary. The iat its issuer asserts does not decide the order.
  2. A receipt stands only with evidence that it was registered, directly or
     through its covering epoch, before that boundary. A registration at or
     after the boundary does not show the receipt was produced after closure,
     but it does not show precedence either, so the receipt fails. A missing TS
     time establishes no order and fails the same way.
  3. key-compromise (reason 1) keeps -03's rejection: registration before the
     revocation does not show signing before the compromise.
  4. Other reasons are not settled here and keep -03's rejection.
  5. Applicable revocations obtained independently of the Bundle producer are
     considered. The lookup file stands for such evidence. It is not an
     authenticated TS query and says nothing about completeness or freshness.
"""
import json
import pathlib
import runpy

import cbor2

HERE = pathlib.Path(__file__).resolve().parent
T = runpy.run_path(str(HERE / "test_bundle.py"))  # builder and -03 verifier
V, enc, digest, statement = T["V"], T["enc"], T["digest"], T["statement"]
build, default_log, edit, run = T["build"], T["default_log"], T["edit"], T["run"]
HARNESS, AGENT, S0 = T["HARNESS"], T["AGENT"], T["S0"]
statement_digest = T["statement_digest"]
CRED_REF = statement_digest(V["agent_cred_ss"])  # -04: digest of the Signed Statement as registered
OUT = HERE / "revocation-order"
REASON = {1: "key-compromise", 5: "closed"}


def revocation(reason, iat):
    return statement(HARNESS, AGENT, {1: 8, 2: CRED_REF, 3: reason, 4: iat})


def parse(tagged):
    phdr, unprot, payload, _ = tagged.value
    times = []
    for raw in unprot[394]:
        rh = cbor2.loads(cbor2.loads(raw).value[0])
        if 6 in rh.get(15, {}):
            times.append(rh[15][6])
    return cbor2.loads(phdr)[15][1], cbor2.loads(payload), min(times, default=None)


def proposed(bundle, cp, lookup):
    """The proposed rule above, applied after every other -03 step passes."""
    stmts = [parse(t) for t in bundle[1]]
    base = edit(bundle, lambda b: b.__setitem__(
        1, [t for t, (_, m, _) in zip(b[1], stmts) if m[1] != 8]))
    res, _ = run(base, cp)
    if res != "PASS":
        return res
    receipt_times = [t for _, m, t in stmts if m[1] == 6]  # every receipt sits in an epoch
    revs = [s for s in stmts if s[1][1] == 8] + [parse(t) for t in lookup]
    for iss, m, t in revs:
        if iss != HARNESS or bytes(m[2][1]) != bytes(CRED_REF[1]):
            continue
        if m[3] != 5:  # key-compromise and unsettled reasons keep -03's rejection
            return (4, "E_CREDENTIAL")
        if t is None or any(rt is None for rt in receipt_times):
            return (4, "E_CREDENTIAL")  # no TS time, so no order is established
        if any(rt >= t for rt in receipt_times):
            return (4, "E_CREDENTIAL")  # precedence not established
    return "PASS"


def cases():
    E1, E2 = S0 + 1, S0 + 10  # TS times of epoch1 and epoch2 (test_bundle.default_log)
    def with_rev(reason, iat, at):
        # The TS log is append-only, so the revocation goes in at its own time.
        log = default_log()
        i = next((k for k, (_, _, w) in enumerate(log) if w is not None and w > at), len(log))
        return log[:i] + [("revocation", revocation(reason, iat), at)] + log[i:]

    def without_rev(b):
        rev = next(t for t in b[1] if parse(t)[1][1] == 8)
        return edit(b, lambda x: x.__setitem__(
            1, [t for t in x[1] if parse(t)[1][1] != 8])), rev

    # R1: closed after both epochs, with an iat backdated before every receipt
    b, cp = build(with_rev(5, S0 - 200, S0 + 20))
    yield ("R1", "closed after every receipt was registered, iat backdated before them",
           b, cp, [], "Every receipt's TS time precedes the revocation's TS time. The "
           "backdated iat is the revoker's claim and does not move the revocation earlier.")

    # R2: closed between the epochs
    b, cp = build(with_rev(5, S0 + 5, S0 + 5))
    yield ("R2", "closed between epoch1 and epoch2", b, cp, [],
           "Receipts in epoch2 were registered after the revocation, so the Bundle fails. "
           "A verifier that compares only receipt ts with the revocation's iat would agree "
           "here and disagree on R1.")

    # E1: closed at the same TS time as epoch2, the boundary of the comparison
    b, cp = build(with_rev(5, E2, E2))
    yield ("E1", "closed at the same TS time as epoch2", b, cp, [],
           "Equal TS times do not show that epoch2 was registered before the closure, "
           "so its receipts fail under rule 2.")

    # R3: the Appendix A key-compromise revocation, after both epochs
    b, cp = build(with_rev(1, S0 + 20, S0 + 20))
    yield ("R3", "key-compromise after every receipt was registered", b, cp, [],
           "Registration before the revocation does not show signing before the compromise, "
           "so the proposed rule keeps -03's result.")

    # O1: closed between the epochs, registered on the TS, left out of the Bundle
    b, cp = build(with_rev(5, S0 + 5, S0 + 5))
    b, rev = without_rev(b)
    yield ("O1", "revocation between the epochs, left out of the Bundle, found by the verifier",
           b, cp, [rev],
           "The verifier finds the revocation on the TS. Leaving it out of the Bundle does "
           "not change the result of R2.")

    # O2: control, the omitted revocation came after every receipt
    b, cp = build(with_rev(5, S0 + 20, S0 + 20))
    b, rev = without_rev(b)
    yield ("O2", "control: omitted revocation after every receipt, found by the verifier",
           b, cp, [rev],
           "No receipt was registered after the revocation, so it changes nothing.")

    # O3: control, the verifier's lookup finds nothing
    b, cp = build()
    yield ("O3", "control: no revocation anywhere", b, cp, [], "Nothing to apply.")


def show(r):
    return r if r == "PASS" else f"step {r[0]} {r[1]}"


def main():
    OUT.mkdir(exist_ok=True)
    rows = []
    for cid, name, bundle, cp, lookup, why in cases():
        r03, _ = run(bundle, cp)
        prop = proposed(bundle, cp, lookup)
        (OUT / f"{cid}.cbor").write_bytes(enc(bundle))
        for t in lookup:
            (OUT / f"{cid}.lookup.cbor").write_bytes(enc(t))
        rows.append({"id": cid, "case": name, "result_03": show(r03), "proposed": show(prop),
                     "lookup": bool(lookup), "why": why})
        print(f"{cid}  -03: {show(r03):<20} proposed: {show(prop):<20} {name}")
    (OUT / "cases.json").write_text(json.dumps(rows, indent=1) + "\n")


if __name__ == "__main__":
    main()
