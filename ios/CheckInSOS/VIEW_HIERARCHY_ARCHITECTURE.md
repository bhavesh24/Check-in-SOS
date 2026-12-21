# CheckInSOS — View Hierarchy Architecture

The `CheckInSOS` app target is the **presentation layer**. It uses SwiftUI with MVVM, and its ViewModels
call Domain use cases. The entities and use cases are described in
[`../Packages/CheckInCore/DATA_MODEL_ARCHITECTURE.md`](../Packages/CheckInCore/DATA_MODEL_ARCHITECTURE.md).
Screen copy, step counts and test IDs come from [`docs/screens.md`](../../docs/screens.md); the Android app
mirrors this structure ([`android/app/VIEW_HIERARCHY_ARCHITECTURE.md`](../../android/app/VIEW_HIERARCHY_ARCHITECTURE.md)).

```
CheckInSOS/
├── App/            entry point, composition root, router
├── DesignSystem/   reusable components and theming
├── Features/       one folder per screen: XView + XViewModel
│   ├── Home/  OlderAdult/  Family/  Neighbour/  Hospital/
│   └── Shared/     cross-flow types and the shared HelpAlert screen
└── Previews/       every #Preview (excluded from coverage)
```

---

## 1. App shell

| File | Responsibility |
|---|---|
| [`App/CheckInSOSApp.swift`](App/CheckInSOSApp.swift) | `@main`. Builds the `AppContainer` from the launch arguments. With `-ui-testing` it also turns off animations. |
| [`App/AppContainer.swift`](App/AppContainer.swift) | The composition root, and the **only** presentation file that imports `Data`. It wires repositories → use cases → ViewModels through `make…` factories. `-ui-testing` gives fresh mock data, `FixedTimeProvider(fixedNow)` and UTC. |
| [`App/AppRouter.swift`](App/AppRouter.swift) | `Route` (one case per pushed screen), `AppRouter` (owns the `[Route]` path) and `RootView` (maps routes onto screens). |

```
CheckInSOSApp
└── WindowGroup
    └── RootView(container:)
        └── NavigationStack(path: $router.path)
            ├── HomeView                                  ← root
            └── .navigationDestination(for: Route.self)
                └── screen(route).roleTheme(route.role)   ← one screen per Route
```

### Navigation model

- ViewModels **never** see the router. They report outcomes through closures (`onSubmitted`, `onAlert`,
  `onNext`, …), and `RootView.screen(_:)` maps each one onto `push`, `pop`, `popToRoot` or `popTo(_:)`.
- `popTo(route)` goes back to the last occurrence of `route`, such as the Neighbours or Patients list, or
  to Home if that route isn't on the stack.
- Alert screens pass an `AlertSummary`, a small `Hashable` copy of `Alert`, inside their `Route` cases.
- `Route.role` gives the theme for the flow: every screen after a Home card uses that card's colour.

### Screen pattern

```swift
struct XView: View {
    @State var viewModel: XViewModel                 // @MainActor @Observable
    var body: some View {
        FlowScreen(step:totalSteps:errorMessage:) { content } actions: { buttons }
            .navigationTitle(…)
            .withBackButton()                         // custom back (nav.back), edge swipe kept
            .task { await viewModel.load() }          // when the screen loads data
    }
}
```

Views only render state and forward intents. Every interactive element has the
`accessibilityIdentifier` listed in `docs/screens.md`.

---

## 2. Shared layout: `FlowScreen`

[`DesignSystem/FlowScreen.swift`](DesignSystem/FlowScreen.swift)

```
FlowScreen
├── ScrollView
│   └── VStack
│       ├── StepProgress      (multi-step flows only)
│       ├── content
│       └── ErrorBanner       (when errorMessage != nil)
└── safeAreaInset(.bottom)
    └── "actionBar"           (pinned buttons; omitted when actions is EmptyView)
```

---

## 3. Flows and screens

### 3.1 Home

| Screen | Files | Hierarchy | Outcome |
|---|---|---|---|
| Home | [`HomeView`](Features/Home/HomeView.swift) · [`HomeViewModel`](Features/Home/HomeViewModel.swift) | "Are you" header → 4 × `RoleCard` | `onSelect(role)` → push `AppRouter.route(for:)` |

### 3.2 Older adult (2 steps, teal)

```
Home ─► Assessment ─► Score ─► (Done) Home
             └──────► NoCheckIn
```

| Screen | Files | Hierarchy | Use case → outcome |
|---|---|---|---|
| Assessment (1/2) | [`AssessmentView`](Features/OlderAdult/Assessment/AssessmentView.swift) · [`AssessmentViewModel`](Features/OlderAdult/Assessment/AssessmentViewModel.swift) | 2 × `ChoiceGrid` of `ChoiceTile` (physical, mood) | `SubmitAssessment` → push `.score`; a second action pushes `.noCheckIn` |
| Score (2/2) | [`ScoreView`](Features/OlderAdult/Score/ScoreView.swift) · [`ScoreViewModel`](Features/OlderAdult/Score/ScoreViewModel.swift) | `ScoreRing` (coloured by `ScoreBand`), reassurance and "neighbour notified" `MessageText`s | Done → pop to root |
| No check-in | [`NoCheckInView`](Features/OlderAdult/NoCheckIn/NoCheckInView.swift) · [`NoCheckInViewModel`](Features/OlderAdult/NoCheckIn/NoCheckInViewModel.swift) | Bell icon + `MessageText`, no action bar | — |

### 3.3 Family (purple)

```
Home ─► LovedOnes ─► Status ─┬─► EditNeighbour ─► (Save) Status
                             └─► Timeline
```

| Screen | Files | Hierarchy | Use case → outcome |
|---|---|---|---|
| Loved ones | [`LovedOnesView`](Features/Family/LovedOnes/LovedOnesView.swift) · [`LovedOnesViewModel`](Features/Family/LovedOnes/LovedOnesViewModel.swift) | `GroupedList` of `PersonRow` | `GetLovedOnes`; tap a row → push `.status(id)` |
| Status | [`StatusView`](Features/Family/Status/StatusView.swift) · [`StatusViewModel`](Features/Family/Status/StatusViewModel.swift) | `ScoreRing` (or `ScoreNumeral` when there's no score) + last check-in label; neighbour card (`InitialsAvatar` + edit button); `ScoreTrendChart` | `GetLovedOneStatus`, `GetScoreHistory`; push `.editNeighbour` / `.timeline` |
| Edit neighbour | [`EditNeighbourView`](Features/Family/EditNeighbour/EditNeighbourView.swift) · [`EditNeighbourViewModel`](Features/Family/EditNeighbour/EditNeighbourViewModel.swift) | Heading, `ErrorBanner` above the fields, vertical-axis `TextField`s, fixed +44 prefix; keyboard toolbar "Done" | `UpdateNeighbour`; Save → pop |
| Timeline | [`TimelineView`](Features/Family/Timeline/TimelineView.swift) · [`TimelineViewModel`](Features/Family/Timeline/TimelineViewModel.swift) | `TimelineRow` list (coloured by severity); `MessageText` when empty | `GetTimeline` |

### 3.4 Neighbour (4 steps, orange)

```
Home ─► Neighbours ─► HelpAlert ─► Reached ─► Escalate ─┬─ "All OK" ────────► Neighbours
          (simulate)    (1/4)        (2/4)      (3/4)    └─ 999/111 ─► Alive ─► Neighbours
                                                                       (4/4)
```

| Screen | Files | Hierarchy | Use case → outcome |
|---|---|---|---|
| Neighbours | [`NeighboursView`](Features/Neighbour/Neighbours/NeighboursView.swift) · [`NeighboursViewModel`](Features/Neighbour/Neighbours/NeighboursViewModel.swift) | `GroupedList` of `PersonRow`; "Simulate alert" button | `GetNeighbours`; `SimulateAlert(.neighbour)` → push `.neighbourAlert` |
| Help alert | see §3.6 | | `AcknowledgeAlert` → push `.reached` |
| On your way | [`ReachedView`](Features/Neighbour/Reached/ReachedView.swift) · [`ReachedViewModel`](Features/Neighbour/Reached/ReachedViewModel.swift) | `MessageText`; "I have reached" button | `MarkArrived` → push `.escalate` |
| Escalate | [`EscalateView`](Features/Neighbour/Escalate/EscalateView.swift) · [`EscalateViewModel`](Features/Neighbour/Escalate/EscalateViewModel.swift) | "Do you want to escalate?"; "No, All OK!" / "Yes, Alert emergency services"; `confirmationDialog` with 999 / 111 / Cancel | `RecordCareOutcome(.allOk)` → `popTo(.neighbours)`; `EscalateAlert` → dialog → push `.alive(number)` |
| Emergency | [`AliveView`](Features/Neighbour/Alive/AliveView.swift) · [`AliveViewModel`](Features/Neighbour/Alive/AliveViewModel.swift) | "Demo: would call …" label, "Are they alive?" No / Yes | `RecordCareOutcome(.alive / .deceased)` → `popTo(.neighbours)` |

> The 999/111 buttons **never dial**. The Alive screen shows "Demo: would call 999" instead.

### 3.5 Hospital (5 steps, blue)

```
Home ─► Patients ─► HelpAlert ─► CareStep(inCare) ─► recovering ─Yes─► recovered ──────────────► Patients
          (simulate)   (1/5)          (2/5)            (3/5)    └No──► badCondition ─Yes─► patientAlive ─► Patients
                                                                         (4/5)  └No────► Patients   (5/5)
```

| Screen | Files | Hierarchy | Use case → outcome |
|---|---|---|---|
| Patients | [`PatientsView`](Features/Hospital/Patients/PatientsView.swift) · [`PatientsViewModel`](Features/Hospital/Patients/PatientsViewModel.swift) | `GroupedList` of `PersonRow`; simulate button | `GetPatients`; `SimulateAlert(.hospital)` → push `.hospitalAlert` |
| Hospital alert | see §3.6 | | `AcknowledgeAlert` → push `.careStep(.inCare)` |
| Care step | [`CareStepView`](Features/Hospital/CareStep/CareStepView.swift) · [`CareStepViewModel`](Features/Hospital/CareStep/CareStepViewModel.swift) · [`CareStep`](Features/Hospital/CareStep/CareStep.swift) | Question `MessageText`; one button per `Answer` ("Yes" is primary, the rest secondary) | `RecordCareOutcome` when the answer has an outcome → push the next step, or `popTo(.patients)` |

`CareStep` is a **table**. Each case gives a `title`, `heading`, `stepNumber` and `answers`, and each
`Answer` holds its `title`, `testID`, optional `CareOutcome` and optional `next` step. To change the
hospital flow, edit this table instead of adding new screens.

### 3.6 Shared help alert

| Screen | Files | Hierarchy |
|---|---|---|
| Help / Hospital alert | [`HelpAlertView`](Features/Shared/HelpAlert/HelpAlertView.swift) · [`HelpAlertViewModel`](Features/Shared/HelpAlert/HelpAlertViewModel.swift) | `UrgentBanner` → `MessageText` → `CountdownRing`; Accept button |

- One screen serves both recipients. Test IDs are prefixed `alert.` (neighbour) or `hospitalAlert.`.
- A `.task` loop calls `viewModel.tick()` once a second, and the countdown is worked out from the injected
  `TimeProvider`.
- On Accept, `RootView` sends the flow on by `recipient`: `.reached` for a neighbour, `.careStep(.inCare)`
  for a hospital.

### Shared presentation types — [`Features/Shared`](Features/Shared)

| Type | File | Purpose |
|---|---|---|
| `AlertSummary` | [`PresentationSupport.swift`](Features/Shared/PresentationSupport.swift) | The alert fields that travel inside a `Route` |
| `FlowSteps` | same | Step counts: older adult 2, neighbour 4, hospital 5 |
| `DisplayText` | same | Shared copy: score text, "Today, 08:00" dates, initials, `mm:ss` countdown, generic error |
| `ScoreBand` | [`ScoreBand.swift`](Features/Shared/ScoreBand.swift) | good / mild / moderate / severe, matching the `EscalationPolicy` bands |

---

## 4. Design system

[`DesignSystem/`](DesignSystem)

| Purpose | Components |
|---|---|
| Layout | [`FlowScreen`, `MessageText`](DesignSystem/FlowScreen.swift) · [`GroupedList`](DesignSystem/GroupedList.swift) · [`TimelineRow`, `AdaptiveStack`](DesignSystem/TimelineRow.swift) |
| Controls | [`RoleCard`](DesignSystem/RoleCard.swift) · [`ChoiceTile`, `ChoiceGrid`](DesignSystem/ChoiceTile.swift) · [`.primary` / `.secondary` button styles](DesignSystem/Buttons.swift) · [`withBackButton()`](DesignSystem/BackNavigation.swift) |
| Data display | [`ScoreRing`](DesignSystem/ScoreRing.swift) · [`ScoreNumeral`](DesignSystem/ScoreNumeral.swift) · [`ScorePill`](DesignSystem/ScorePill.swift) · [`ScoreTrendChart`](DesignSystem/ScoreTrendChart.swift) · [`PersonRow`](DesignSystem/PersonRow.swift) · [`InitialsAvatar`](DesignSystem/InitialsAvatar.swift) |
| Status | [`StepProgress`](DesignSystem/StepProgress.swift) · [`CountdownRing`](DesignSystem/CountdownRing.swift) · [`UrgentBanner`](DesignSystem/UrgentBanner.swift) · [`ErrorBanner`](DesignSystem/ErrorBanner.swift) |
| Theming | [`Theme`, `RoleTheme`, `HexPair`](DesignSystem/Theme.swift) |

### Theming

- `Theme` holds the static tokens: text colours, spacing, corner radius, minimum touch target and status colours.
- `RoleTheme.forRole(_:)` gives each role's `primary`, `onPrimary` and `surfaceTint` as light/dark `HexPair`s:
  teal for older adult, purple for family, blue for hospital and orange for neighbour.
- `RootView` applies `.roleTheme(route.role)` to every destination. Components read
  `@Environment(\.roleTheme)`. **Never use a fixed teal `primary` inside a component.**

---

## 5. Testing the presentation layer

| Suite | Location | What it checks |
|---|---|---|
| ViewModel unit tests | [`../CheckInSOSTests`](../CheckInSOSTests), with fakes in [`Fakes/FakeStore.swift`](../CheckInSOSTests/Fakes/FakeStore.swift) | State changes and outcome closures, without any navigation |
| UI flows | [`../CheckInSOSUITests/Flows`](../CheckInSOSUITests/Flows) | Each role's flow end to end, plus navigation, landscape and accessibility audits |
| Robots | [`../CheckInSOSUITests/Robots`](../CheckInSOSUITests/Robots) | Page objects; [`Robot.swift`](../CheckInSOSUITests/Robots/Robot.swift) handles the XCUITest quirks (`tapAboveBar`, popover dismissal, `audit()`) |

Gate: UI tests alone must cover ≥ 80% of `Features/`, `DesignSystem/` and `App/AppRouter.swift`
(`scripts/check_ios_coverage.py --scope presentation`).

---

## 6. Adding a screen

1. Specify it in [`docs/screens.md`](../../docs/screens.md) first, and build the same screen on Android.
2. Create `Features/<Flow>/<Screen>/<Screen>View.swift` and `<Screen>ViewModel.swift`.
3. Add a `Route` case, give it a `role`, and map it in `RootView.screen(_:)`.
4. Add a `make<Screen>` factory to `AppContainer` that takes outcome closures. It must not take the router.
5. Build the screen from `FlowScreen` and existing components, and give every control its test ID.
6. Put its `#Preview` in [`Previews/Previews.swift`](Previews/Previews.swift), then add ViewModel tests
   and a robot and flow test.
