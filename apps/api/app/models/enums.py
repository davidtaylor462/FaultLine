import enum


class Role(enum.StrEnum):
    VIEWER = "viewer"
    ENGINEER = "engineer"
    ADMIN = "admin"


class VisibilityScope(enum.StrEnum):
    TEAM = "team"  # only members of the owning team
    ORG = "org"  # every team


class Criticality(enum.StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class EventType(enum.StrEnum):
    LOG = "log"
    DEPLOY = "deploy"
    METRIC_ANOMALY = "metric_anomaly"
    ALERT = "alert"


class Severity(enum.StrEnum):
    DEBUG = "debug"
    INFO = "info"
    WARN = "warn"
    ERROR = "error"
    FATAL = "fatal"


class DocumentKind(enum.StrEnum):
    RUNBOOK = "runbook"
    POSTMORTEM = "postmortem"
    ARCHITECTURE = "architecture"


class IncidentStatus(enum.StrEnum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"


class RunState(enum.StrEnum):
    """Investigation state machine. Persisted so a crashed worker can resume."""

    INIT = "INIT"
    BLAST_RADIUS = "BLAST_RADIUS"
    CORRELATE_EVENTS = "CORRELATE_EVENTS"
    GRAPHRAG_RETRIEVE = "GRAPHRAG_RETRIEVE"
    SYNTHESIZE_HYPOTHESIS = "SYNTHESIZE_HYPOTHESIS"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTED = "EXECUTED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
