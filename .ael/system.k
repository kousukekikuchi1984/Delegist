import ael
import ael.impl
import ael.ref

ael.Component("dispatcher") {
    title = "Foreground dispatcher"
    statement = "Owns the delegated turn, outcome classification, report persistence, and receipt emission."
    implements = [ref.interface("execution_receipt")]
    preserves = [ref.invariant("INV-003"), ref.invariant("INV-004"), ref.invariant("INV-005")]
    uses = [ref.component("event_reader"), ref.component("backend_probe")]
}

ael.Component("event_reader") {
    title = "ACP event reader"
    statement = "Extracts execution evidence from the stream."
    forbids = [ael.Forbid(ref.component("backend_probe")) {
        reason = "Evidence parsing must stay independent of backend discovery and version admission."
    }]
}

ael.Component("backend_probe") {
    title = "Backend admission"
    statement = "Checks the pinned backend version before execution."
}

ael.Interface("execution_receipt") {
    title = "Execution receipt"
    statement = "Publishes execution status and a local report reference when available."
    mechanism = "format"
    preserves = [ref.invariant("INV-003"), ref.invariant("INV-004"), ref.invariant("INV-005")]
}

ael.Invariant("INV-003") {
    title = "Bounded receipt"
    statement = "Apply the receipt budget in Lean and count the encoded bytes at the Rust boundary."
    category = "budget"
    scope = [ref.component("dispatcher"), ref.interface("execution_receipt")]
}

ael.Invariant("INV-004") {
    title = "No false completion"
    statement = "Use the existing completeness predicate and modeled turn evidence."
    scope = [ref.component("dispatcher"), ref.component("event_reader"), ref.interface("execution_receipt")]
}

ael.Invariant("INV-005") {
    title = "Unknown preservation"
    statement = "Keep uncertainty when the formal outcome rules cannot establish a terminal result."
    scope = [ref.component("dispatcher"), ref.component("event_reader"), ref.interface("execution_receipt")]
}

ael.Assumption("host_acceptance") {
    title = "Host-owned acceptance"
    statement = "The host independently verifies the work and reconciles uncertain effects."
    if_broken = "An execution status may be treated as proof of task success or permission to retry."
}

ael.Constraint("pinned_backend") {
    title = "Pinned backend admission"
    statement = "Reject unsupported backend versions before starting a turn."
    category = "compatibility"
    scope = [ref.component("dispatcher"), ref.component("backend_probe")]
}

ael.Decision("foreground_execution") {
    title = "Execution stays a foreground operation"
    statement = "Keep one delegated turn and one receipt when delivery succeeds. Keep retries, fallback, resource allocation, and task acceptance with the host. The dispatcher needs no daemon or extra inference."
    rationale = "A single invocation can report the evidence it observed. The host owns follow-up work and recovery."
    governs = [ref.component("dispatcher"), ref.interface("execution_receipt")]
    assumes = [ref.assumption("host_acceptance")]
}

impl.Bind(ref.component("dispatcher")) {
    owns = [impl.glob("src/main.rs"), impl.glob("src/acp.rs")]
    code = [
        impl.symbol("outcome", "src/main.rs"),
        impl.symbol("classify_exit", "src/main.rs"),
        impl.symbol("execute", "src/main.rs"),
    ]
}

impl.Bind(ref.component("event_reader")) {
    owns = [impl.glob("src/events.rs")]
}

impl.Bind(ref.component("backend_probe")) {
    owns = [impl.glob("src/doctor.rs"), impl.glob("src/version.rs")]
}

impl.Bind(ref.interface("execution_receipt")) {
    code = [impl.symbol("Reply::encode", "src/main.rs")]
}

impl.Bind(ref.invariant("INV-003")) {
    verified_by = [
        impl.file("formal/Delegist/Contract.lean", "Lean receipt_budget"),
        impl.symbol("tests::receipt_budget_counts_utf8_and_preserves_classification", "src/main.rs"),
    ]
}

impl.Bind(ref.invariant("INV-004")) {
    verified_by = [
        impl.file("formal/Delegist/Contract.lean", "Lean completed_iff"),
        impl.file("formal/Delegist/Lifecycle.lean", "Veil noFalseCompletion"),
        impl.symbol("malformed_oversized_and_mismatched_frames_cannot_complete", "tests/contract.rs"),
        impl.symbol("tests::classifier_matches_the_formal_outcome_vectors", "src/main.rs"),
    ]
}

impl.Bind(ref.invariant("INV-005")) {
    verified_by = [
        impl.file("formal/Delegist/Contract.lean", "Lean unknown_iff and lost_artifact_unknown"),
        impl.file("formal/Delegist/Lifecycle.lean", "Veil sealedOutcome, lostArtifactIsUnknown and unknownReceipt"),
        impl.symbol("tests::classifier_matches_the_formal_outcome_vectors", "src/main.rs"),
        impl.symbol("tests::report_write_failure_overrides_terminal_evidence", "src/main.rs"),
    ]
}

impl.Bind(ref.constraint("pinned_backend")) {
    verified_by = [impl.symbol("preflight_errors", "tests/contract.rs")]
}
