# CheckInCore — Data Model Architecture

`CheckInCore` is the local Swift package holding the **Domain** and **Data** layers of the iOS app.
The presentation layer (`CheckInSOS` app target) is described in
[`../../CheckInSOS/VIEW_HIERARCHY_ARCHITECTURE.md`](../../CheckInSOS/VIEW_HIERARCHY_ARCHITECTURE.md).
Copy, flows, mock data and domain rules are specified in [`docs/screens.md`](../../../docs/screens.md);
the Android `domain` and `data` modules mirror everything here
([`android/DATA_MODEL_ARCHITECTURE.md`](../../../android/DATA_MODEL_ARCHITECTURE.md)).

```
┌──────────────────────────┐
│ CheckInSOS (Presentation)│  imports Domain; Data only in AppContainer
└────────────┬─────────────┘
             ▼
┌──────────────────────────┐      ┌──────────────────────────┐
│ Domain                   │ ◄─── │ Data                     │
│ entities, services,      │      │ MockDataSource (actor),  │
│ repository protocols,    │      │ MockFixtures,            │
│ use cases                │      │ …RepositoryImpl          │
└──────────────────────────┘      └──────────────────────────┘
```

| Target | Depends on | Rule |
|---|---|---|
| `Domain` | Foundation only | No UI frameworks, no Data imports |
| `Data` | `Domain` | Implements Domain's repository protocols |
| `DomainTests`, `DataTests` | the target under test | Swift Testing; fakes in [`Tests/DomainTests/Fakes.swift`](Tests/DomainTests/Fakes.swift) |

Defined in [`Package.swift`](Package.swift) (Swift tools 6.0, strict concurrency; iOS 17 / macOS 14).

---

## 1. Entities

All entities are `Sendable` value types in [`Sources/Domain/Entities`](Sources/Domain/Entities).

### People — [`People.swift`](Sources/Domain/Entities/People.swift)

| Type | Fields | Notes |
|---|---|---|
| `OlderAdult` | `id`, `name`, `latestScore: Int?`, `lastCheckIn: Date?`, `neighbour` | The person who checks in daily. `nil` score/date = never checked in. |
| `Neighbour` | `firstName`, `middleName`, `lastName`, `email`, `mobile` | The 1st-level contact. `displayName` omits the middle name. |
| `Patient` | `id`, `name`, `olderAdultId`, `latestScore: Int?` | An older adult as seen by a hospital. |

### Roles — [`Role.swift`](Sources/Domain/Entities/Role.swift)

`Role`: `olderAdult`, `family`, `hospital`, `neighbour` — the four Home cards.

### Check-in — [`Assessment.swift`](Sources/Domain/Entities/Assessment.swift)

| Type | Values |
|---|---|
| `PhysicalWellbeing` | `fine`, `good`, `ill`, `verySick` |
| `Mood` | `happy`, `pleasant`, `anxious`, `depressed` |
| `Assessment` | `physical` + `mood` (input) |
| `AssessmentResult` | `score`, `neighbourNotified` (output of `SubmitAssessment`) |

### Alerts — [`Alert.swift`](Sources/Domain/Entities/Alert.swift)

`Alert` is a help request about one older adult:

| Field | Meaning |
|---|---|
| `id`, `olderAdultId`, `subjectName` | Who it's about |
| `recipient: AlertRecipient` | `.neighbour` (level 1) or `.hospital` (level 2); raw value = escalation level |
| `score: Int?` | Score that triggered it; `nil` = missed check-in |
| `raisedAt`, `acknowledgeBy` | Deadline drives the countdown via `secondsRemaining(at:)` (never negative) |
| `status: AlertStatus` | The only mutable field |

```
AlertStatus:  pending ──► acknowledged ──► arrived ──► escalated
                  └────────────┴──────────────┴───────────┴──► resolved
                                     (terminal CareOutcome)
```

### Outcomes — [`CareOutcome.swift`](Sources/Domain/Entities/CareOutcome.swift)

`allOk`, `inCare`, `recovering`, `recovered`, `badCondition`, `alive`, `deceased`.
`resolvesAlert` is `true` for the terminal outcomes: **allOk, recovered, alive, deceased**.

### History — [`ScoreRecord.swift`](Sources/Domain/Entities/ScoreRecord.swift), [`TimelineEvent.swift`](Sources/Domain/Entities/TimelineEvent.swift)

- `ScoreRecord(score, date)` — one past check-in, used for the family trend chart.
- `TimelineEvent(id, olderAdultId, date, kind)` — the per-person audit trail.
- `TimelineEventKind` owns its display copy (`title`) and `severity` (`critical` / `warning` / `ok`):

| Kind | Title | Severity |
|---|---|---|
| `score(n)` | "Score n" | ok if n ≥ 70, else critical |
| `missedCheckIn` | "Missed check-in" | critical |
| `notificationSent(level)` | "Notification sent to 1st level" | critical |
| `acknowledged(level)` | "1st level acknowledged" | warning |
| `neighbourReached` | "Neighbour reached" | ok |
| `escalated(level)` | "Escalation to 2nd level" | critical |
| `careOutcome(o)` | e.g. "In care in hospital" | warning (inCare), critical (badCondition, deceased), else ok |

### Errors — [`DomainError.swift`](Sources/Domain/Entities/DomainError.swift)

- `DomainError`: `notFound(id)`, `noAlertSubject`, `invalidNeighbour(NeighbourValidationError)`.
- `NeighbourValidationError`: `firstNameRequired`, `lastNameRequired`, `invalidEmail`, `invalidMobile`,
  each with the user-facing `message` shown in `editNeighbour.error`.

### Relationships

```
OlderAdult 1 ── 1 Neighbour
OlderAdult 1 ── * ScoreRecord     (score history)
OlderAdult 1 ── * TimelineEvent   (by olderAdultId)
OlderAdult 1 ── * Alert           (by olderAdultId)
Patient    * ── 1 OlderAdult      (by olderAdultId)
```

---

## 2. Domain services

Stateless rules in [`Sources/Domain/Services`](Sources/Domain/Services).

| Service | Rule |
|---|---|
| [`ScoreCalculator`](Sources/Domain/Services/ScoreCalculator.swift) | **Placeholder formula.** Physical points (fine 50, good 38, ill 20, verySick 5) + mood points (happy 50, pleasant 38, anxious 18, depressed 5). Good+Pleasant = 76, Ill+Anxious = 38. `isGood` = score ≥ 70. |
| [`EscalationPolicy`](Sources/Domain/Services/EscalationPolicy.swift) | Acknowledgement timeout: ≥ 70 → no alert; 50–69 → 30 min; 30–49 → 20 min; 0–29 → 15 min; missed check-in → 15 min (placeholder). |
| [`NeighbourValidator`](Sources/Domain/Services/NeighbourValidator.swift) | Trims fields, then requires first and last name, a valid email, and a UK mobile (strip spaces/dashes and a `+44`/`0` prefix; 9–10 digits remain). Throws the first rule broken. |
| [`TimeProvider`](Sources/Domain/Services/TimeProvider.swift) | Injectable clock: `SystemTimeProvider` (live) and `FixedTimeProvider` (tests). Not named `Clock` to avoid clashing with Swift's protocol. |

---

## 3. Repositories

Protocols in [`Sources/Domain/Repositories/Repositories.swift`](Sources/Domain/Repositories/Repositories.swift);
every method is `async throws`.

| Protocol | Operations |
|---|---|
| `OlderAdultRepository` | `lovedOnes()`, `neighbours()`, `olderAdult(id:)`, `updateNeighbour(…)`, `recordScore(…)`, `scoreHistory(…)` |
| `PatientRepository` | `patients()` |
| `AlertRepository` | `create(…)`, `alert(id:)`, `updateStatus(…)` |
| `TimelineRepository` | `events(olderAdultId:)`, `append(…)` |

---

## 4. Use cases

One action each, invoked with `callAsFunction`, in [`Sources/Domain/UseCases`](Sources/Domain/UseCases).

### Older adult — [`OlderAdultUseCases.swift`](Sources/Domain/UseCases/OlderAdultUseCases.swift)

**`SubmitAssessment`**
1. Score the assessment with `ScoreCalculator`.
2. `recordScore` and append a `score(n)` timeline event.
3. If the score is below 70: create a `.neighbour` alert with the `EscalationPolicy` deadline and append
   `notificationSent(level: 1)`.
4. Return `AssessmentResult(score, neighbourNotified)`.

### Family — [`FamilyUseCases.swift`](Sources/Domain/UseCases/FamilyUseCases.swift)

| Use case | Behaviour |
|---|---|
| `GetLovedOnes` | All older adults the family can see |
| `GetLovedOneStatus` | One older adult (latest score + neighbour) |
| `UpdateNeighbour` | Validates with `NeighbourValidator`, wrapping failures as `DomainError.invalidNeighbour`, then saves |
| `GetScoreHistory` | The last `limit` (7) scores, oldest first |
| `GetTimeline` | Events, oldest first |

### Alerts — [`AlertUseCases.swift`](Sources/Domain/UseCases/AlertUseCases.swift)

| Use case | Status change | Timeline event |
|---|---|---|
| `GetNeighbours`, `GetPatients` | — | — |
| `SimulateAlert(recipient:)` | creates `pending` | `notificationSent(level)` |
| `AcknowledgeAlert` | → `acknowledged` | `acknowledged(level)` |
| `MarkArrived` | → `arrived` | `neighbourReached` |
| `EscalateAlert` | → `escalated` | `escalated(level + 1)` |
| `RecordCareOutcome` | → `resolved` if terminal, else unchanged | `careOutcome(o)` |

- `SimulateAlert` stands in for a push notification. It picks the **lowest-scoring** person in the
  recipient's list (people with no score are chosen only if nobody has one) and throws `noAlertSubject` for
  an empty list.
- The four status use cases share the internal `AlertTransition` helper: update the status, then append the
  event stamped with `TimeProvider.now()`.

---

## 5. Data layer

In [`Sources/Data`](Sources/Data).

| File | Role |
|---|---|
| [`MockDataSource.swift`](Sources/Data/MockDataSource.swift) | An `actor` that keeps the in-memory store: older adults, alerts keyed by ID, timeline events and score history. Creates IDs `alert-N` and `event-N`. Throws `DomainError.notFound` for unknown IDs. Can later be replaced by a real backend without changing Domain or Presentation. |
| [`Repositories.swift`](Sources/Data/Repositories.swift) | `OlderAdultRepositoryImpl`, `PatientRepositoryImpl`, `AlertRepositoryImpl`, `TimelineRepositoryImpl`: thin structs that pass calls on to the data source. |
| [`MockFixtures.swift`](Sources/Data/MockFixtures.swift) | Seed data shared with Android and `docs/screens.md`. |

### Seed data

| ID | Name | Latest score | Neighbour | Patient |
|---|---|---|---|---|
| `oa-1` | Margaret Wilson (current older adult) | 76 | Alex Brown | `p-3` |
| `oa-2` | Arthur Patel | 38 | Priya Shah | `p-1` |
| `oa-3` | Edith Clarke | none | Tom J Hughes | `p-2` |

- `fixedNow` = 2026-01-15T09:00:00Z. `MockDataSource(now:)` places all seed times relative to `now`.
- Score history: 7 daily scores for Margaret (latest 76) and Arthur (falling to 38). The newest record of
  each list sets `lastCheckIn`.
- Arthur's seed timeline covers a full escalation: score 38 → notified → acknowledged → reached →
  escalated to level 2 → acknowledged → in care → recovered.

---

## 6. Extending the model

1. Change the spec in [`docs/screens.md`](../../../docs/screens.md) first, then make the same change in the
   Android `domain`/`data` modules.
2. New behaviour gets **one new use case**. Don't add methods to an existing one.
3. Keep entities `Sendable` value types, and keep Foundation as the only import in Domain.
4. Add tests to `DomainTests` / `DataTests`. The overall coverage gate is 80%.
