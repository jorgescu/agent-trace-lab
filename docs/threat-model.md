# Trust boundary

The host selects a named fixture and issues its capability set before the model runs. The local rule-based provider and tool observations can suggest actions. Only the executor can authorize and dispatch them. Read tools return small typed observations from synthetic data. Their text carries no authority. Write tools change a synthetic ledger scoped to one run in SQLite. They never access a calendar, user files, a shell, a free-form SQL interpreter, a network endpoint or a model API.

The write target must have appeared in a validated earlier read in the same run. The operation key is derived by the executor from a normalized tool invocation and is unique within the run. The ledger, receipt reuse and the subsequent observation are independently inspectable. A timeout after a committed write can leave one effect even if the run later fails.

Default events contain enumerated stage, tool, decision and provenance codes plus bounded numeric counters. Raw prompts, notes, arguments, values, exception messages and model outputs stay out of SQLite event rows, replay, and SDK span attributes. Only synthetic identifiers can appear in the internal effect table. A hash chain detects accidental trace drift. A party able to rewrite an entire database can also recompute that chain.

Real code execution, arbitrary user-defined tools and paid model adapters are outside this release. Adding one would change the trust boundary. The local HTTP control surface accepts only predeclared fixtures, binds to loopback and checks origin, content type, size, concurrency and rate. The hosted viewer reads frozen recordings.
