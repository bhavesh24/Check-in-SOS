# Android app — View Hierarchy Architecture

The `:app` module is the **presentation layer**. It uses Jetpack Compose with MVVM, and its ViewModels
call Domain use cases. The models and use cases are described in
[`../DATA_MODEL_ARCHITECTURE.md`](../DATA_MODEL_ARCHITECTURE.md).
Screen copy, step counts and test IDs come from [`docs/screens.md`](../../docs/screens.md); the iOS app
mirrors this structure ([`ios/CheckInSOS/VIEW_HIERARCHY_ARCHITECTURE.md`](../../ios/CheckInSOS/VIEW_HIERARCHY_ARCHITECTURE.md)).

Paths below are relative to `src/main/java/uk/checkinsos/app/`.

```
uk.checkinsos.app/
├── MainActivity, AppContainer   entry point and composition root
├── navigation/     type-safe routes and the NavHost
├── designsystem/   reusable composables and theming
├── feature/        one package per screen: XScreen + XUiState + XViewModel
│   ├── home/  olderadult/  family/  neighbour/  hospital/
│   └── shared/     cross-flow types, FlowViewModel and the shared HelpAlert screen
└── previews/       every @Preview (excluded from coverage)
```

---

## 1. App shell

| File | Responsibility |
|---|---|
| [`MainActivity.kt`](src/main/java/uk/checkinsos/app/MainActivity.kt) | Entry point. `enableEdgeToEdge()`, then `setContent { CheckInSosRoot(AppContainer.live) }`. |
| [`AppContainer.kt`](src/main/java/uk/checkinsos/app/AppContainer.kt) | The composition root, and the **only** presentation file that touches `:data`. It wires repositories → use cases → ViewModels through `make…` factories. `AppContainer.live` is one process-wide store on the system clock and zone; `AppContainer.forTesting()` gives fresh mock data, `FixedTimeProvider(FIXED_NOW)` and UTC. |
| [`navigation/Routes.kt`](src/main/java/uk/checkinsos/app/navigation/Routes.kt) | `@Serializable` route objects/classes, one per destination. Alert routes implement `AlertRoute` and carry an `AlertSummary` as flat primitives. |
| [`navigation/AppNavHost.kt`](src/main/java/uk/checkinsos/app/navigation/AppNavHost.kt) | `CheckInSosRoot` (theme + nav host) and `AppNavHost`, which maps each screen's events onto the back stack. |

```
MainActivity
└── setContent
    └── CheckInSosRoot(container)
        └── CheckInTheme
            └── AppNavHost → NavHost(startDestination = Routes.Home)
                ├── composable<Routes.Home>                 ← root, base theme
                ├── themed<Route>(role) { XScreen(…) }      ← RoleTheme(role) around each flow screen
                └── composable<Routes.HelpAlert>            ← RoleTheme(route.role), shared by two flows
```

### Navigation model

- ViewModels **never** see the `NavController` or hold navigation lambdas (they outlive it). Each
  ViewModel sends one-off `Event`s; `XScreen` collects them with `EventEffect` and calls its nav callbacks
  (`onSubmitted`, `onSelect`, `onAccepted`, …), which `AppNavHost` turns into `navigate`, `navigateUp` or
  `popBackStack<Route>(inclusive = false)`.
- `popBackStack<Routes.Neighbours>` / `<Routes.Patients>` / `<Routes.Home>` return to the start of a flow.
- ViewModels are scoped to their back-stack entry and built with `viewModel { container.makeX(…) }`;
  route arguments come from `entry.toRoute<T>()`.
- `Routes.forRole(role)` gives the first screen of each Home card. `AlertRoute.role` themes the shared
  alert screen by recipient.

### Screen pattern

```kotlin
@Composable
fun XScreen(viewModel: XViewModel, onBack: () -> Unit, onNext: (…) -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    EventEffect(viewModel.events) { onNext(it.…) }           // one-off navigation events
    XContent(state, onBack = onBack, onAction = viewModel::action)
}

@Composable
fun XContent(state: XUiState, onBack: () -> Unit, onAction: () -> Unit) {   // stateless
    FlowScreen(title = "…", onBack = onBack, step = …, totalSteps = …, errorMessage = state.errorMessage,
        actions = { PrimaryButton("…", "x.action", onClick = onAction) }) { content }
}
```

```kotlin
abstract class FlowViewModel<S, E>(initial: S) : ViewModel() {
    val state: StateFlow<S>     // immutable XUiState
    val events: Flow<E>         // Channel-backed one-off events
}
```

Views only render state and forward intents. Every interactive element has the `Modifier.testTag` listed
in `docs/screens.md`. Robolectric screen tests render `XContent` directly.

---

## 2. Shared layout: `FlowScreen`

[`designsystem/FlowScreen.kt`](src/main/java/uk/checkinsos/app/designsystem/FlowScreen.kt)

```
FlowScreen  (Scaffold, imePadding)
├── topBar: TopAppBar
│   ├── title         (testTag "screen.title", heading)   ← Android-only tag
│   └── navigationIcon "nav.back"                          (omitted when onBack == null, i.e. Home)
├── content: Column (verticalScroll)
│   ├── StepProgress   (multi-step flows only)
│   ├── content
│   └── ErrorBanner    (when errorMessage != null, "error.message")
└── bottomBar          (pinned actions; omitted when actions == null)
```

The same file holds `MessageText` (large body copy) and `ErrorBanner`.

---

## 3. Flows and screens

Each screen package `feature/<flow>/<screen>/` has `XScreen.kt` (`XScreen` + `XContent`), `XUiState.kt`
and `XViewModel.kt`.

### 3.1 Home

| Screen | Package | Hierarchy | Event → navigation |
|---|---|---|---|
| Home | [`feature/home`](src/main/java/uk/checkinsos/app/feature/home) | "Are you" heading → 4 × `RoleCard` | `onSelect(role)` → `navigate(Routes.forRole(role))` |

### 3.2 Older adult (2 steps, teal)

```
Home ─► Assessment ─► Score ─► (Done) Home
             └──────► NoCheckIn
```

| Screen | Package | Hierarchy | Use case → navigation |
|---|---|---|---|
| Assessment (1/2) | [`olderadult/assessment`](src/main/java/uk/checkinsos/app/feature/olderadult/assessment) | 2 × `ChoiceGrid` of `ChoiceTile` (physical, mood); "Demo: missed check-in" `TextButton`; Submit | `SubmitAssessment` → `Submitted` → `Routes.Score(score, neighbourNotified)`; `MissedCheckIn` → `Routes.NoCheckIn` |
| Score (2/2) | [`olderadult/score`](src/main/java/uk/checkinsos/app/feature/olderadult/score) | `ScoreRing` (coloured by `ScoreBand`), reassurance and "neighbour notified" `MessageText`s; Done | Done → `popBackStack<Routes.Home>` |
| No check-in | [`olderadult/nocheckin`](src/main/java/uk/checkinsos/app/feature/olderadult/nocheckin) | Bell icon + `MessageText`, no action bar | — |

### 3.3 Family (purple)

```
Home ─► LovedOnes ─► Status ─┬─► EditNeighbour ─► (Save) Status
                             └─► Timeline
```

| Screen | Package | Hierarchy | Use case → navigation |
|---|---|---|---|
| Loved ones | [`family/lovedones`](src/main/java/uk/checkinsos/app/feature/family/lovedones) | `GroupedList` of `PersonRow` | `GetLovedOnes`; tap a row → `Routes.Status(id)` |
| Status | [`family/status`](src/main/java/uk/checkinsos/app/feature/family/status) | `ScoreRing` (or `ScoreNumeral` when there's no score) + last check-in label; neighbour card (`InitialsAvatar` + edit `IconButton`); `ScoreTrendChart`; Timeline button | `GetLovedOneStatus`, `GetScoreHistory`; `EditNeighbour` / `Timeline` events → matching routes |
| Edit neighbour | [`family/editneighbour`](src/main/java/uk/checkinsos/app/feature/family/editneighbour) | `OutlinedTextField`s, fixed +44 prefix, `ErrorBanner`; Save | `UpdateNeighbour`; saved → `navigateUp` |
| Timeline | [`family/timeline`](src/main/java/uk/checkinsos/app/feature/family/timeline) | `TimelineRow` list (coloured by severity); `MessageText` when empty | `GetTimeline` |

### 3.4 Neighbour (4 steps, orange)

```
Home ─► Neighbours ─► HelpAlert ─► Reached ─► Escalate ─┬─ "All OK" ────────► Neighbours
          (simulate)    (1/4)        (2/4)      (3/4)    └─ 999/111 ─► Alive ─► Neighbours
                                                                       (4/4)
```

| Screen | Package | Hierarchy | Use case → navigation |
|---|---|---|---|
| Neighbours | [`neighbour/neighbours`](src/main/java/uk/checkinsos/app/feature/neighbour/neighbours) | `GroupedList` of `PersonRow`; "Simulate alert" button | `GetNeighbours`; `SimulateAlert(NEIGHBOUR)` → `Routes.helpAlert(alert)` |
| Help alert | see §3.6 | | `AcknowledgeAlert` → `Routes.reached(alert)` |
| On your way | [`neighbour/reached`](src/main/java/uk/checkinsos/app/feature/neighbour/reached) | `MessageText`; "I have reached" button | `MarkArrived` → `Routes.escalate(alert)` |
| Escalate | [`neighbour/escalate`](src/main/java/uk/checkinsos/app/feature/neighbour/escalate) | "Do you want to escalate?"; "No, All OK!" / "Yes, Alert emergency services"; Material `AlertDialog` with 999 / 111 / Cancel (stands in for the iOS action sheet) | `RecordCareOutcome(ALL_OK)` → `AllOk` → `popBackStack<Routes.Neighbours>`; `EscalateAlert` → dialog → `Called` → `Routes.alive(alert, number)` |
| Emergency | [`neighbour/alive`](src/main/java/uk/checkinsos/app/feature/neighbour/alive) | Phone icon + "Demo: would call …" label, "Are they alive?" No / Yes | `RecordCareOutcome(ALIVE / DECEASED)` → `popBackStack<Routes.Neighbours>` |

> The 999/111 buttons **never dial**. The Alive screen shows "Demo: would call 999" instead.

### 3.5 Hospital (5 steps, blue)

```
Home ─► Patients ─► HelpAlert ─► CareStep(IN_CARE) ─► RECOVERING ─Yes─► RECOVERED ─────────────► Patients
          (simulate)   (1/5)          (2/5)             (3/5)    └No──► BAD_CONDITION ─Yes─► PATIENT_ALIVE ─► Patients
                                                                           (4/5)  └No────► Patients   (5/5)
```

| Screen | Package | Hierarchy | Use case → navigation |
|---|---|---|---|
| Patients | [`hospital/patients`](src/main/java/uk/checkinsos/app/feature/hospital/patients) | `GroupedList` of `PersonRow`; "Simulate alert" button | `GetPatients`; `SimulateAlert(HOSPITAL)` → `Routes.helpAlert(alert)` |
| Hospital alert | see §3.6 | | `AcknowledgeAlert` → `Routes.careStep(IN_CARE, alert)` |
| Care step | [`hospital/carestep`](src/main/java/uk/checkinsos/app/feature/hospital/carestep) (incl. [`CareStep.kt`](src/main/java/uk/checkinsos/app/feature/hospital/carestep/CareStep.kt)) | Question `MessageText`; one button per `Answer` ("Yes" is primary, the rest secondary) | `RecordCareOutcome` when the answer has an outcome → `Event(next, alert)` → `Routes.careStep(next, alert)`, or `popBackStack<Routes.Patients>` when `next == null` |

`CareStep` is a **table** (an enum). Each value gives a `title`, `heading`, `stepNumber` and `answers`, and
each `Answer` holds its `title`, `testTag`, optional `CareOutcome` and optional `next` step. The route
carries the step as its enum name (`CareStepRoute.step`). To change the hospital flow, edit this table
instead of adding new screens.

### 3.6 Shared help alert

| Screen | Package | Hierarchy |
|---|---|---|
| Help / Hospital alert | [`feature/shared/helpalert`](src/main/java/uk/checkinsos/app/feature/shared/helpalert) | `UrgentBanner` → `MessageText` → `CountdownRing`; Accept button |

- One screen serves both recipients. `HelpAlertUiState.tagPrefix` gives test tags prefixed `alert.`
  (neighbour) or `hospitalAlert.`.
- A `LaunchedEffect` loop calls `viewModel.tick()` once a second, and the countdown is worked out from the
  injected `TimeProvider`.
- `Routes.HelpAlert` is registered with plain `composable` and wrapped in `RoleTheme(route.role)`, so it
  takes the neighbour or hospital colour. On Accept, `AppNavHost` sends the flow on by `recipient`:
  `Routes.reached` for a neighbour, `Routes.careStep(IN_CARE)` for a hospital.

### Shared presentation types — [`feature/shared`](src/main/java/uk/checkinsos/app/feature/shared)

| Type | File | Purpose |
|---|---|---|
| `AlertSummary` | [`PresentationSupport.kt`](src/main/java/uk/checkinsos/app/feature/shared/PresentationSupport.kt) | The alert fields that travel inside an `AlertRoute` |
| `FlowSteps` | same | Step counts: older adult 2, neighbour 4, hospital 5 |
| `DisplayText` | same | Shared copy: score text, "Today, 08:00" dates, initials, `mm:ss` countdown, generic error |
| `FlowViewModel`, `EventEffect` | same | ViewModel base (state + event channel) and the composable that collects events |
| `ScoreBand` | [`ScoreBand.kt`](src/main/java/uk/checkinsos/app/feature/shared/ScoreBand.kt) | good / mild / moderate / severe, matching the `EscalationPolicy` bands |

---

## 4. Design system

[`designsystem/`](src/main/java/uk/checkinsos/app/designsystem)

| Purpose | Components |
|---|---|
| Layout | `FlowScreen`, `MessageText`, `ErrorBanner` (`FlowScreen.kt`) · `GroupedList` · `TimelineRow` |
| Controls | `RoleCard` · `ChoiceTile`, `ChoiceGrid` · `PrimaryButton`, `SecondaryButton` (`Buttons.kt`) |
| Data display | `ScoreRing` · `ScoreNumeral` · `ScorePill` · `ScoreTrendChart` · `PersonRow` · `InitialsAvatar` |
| Status | `StepProgress` · `CountdownRing` · `UrgentBanner` |
| Theming | `AppColors`, `Dimens`, `AppTheme`, `CheckInTheme`, `RoleTheme` (`Theme.kt`) |

### Theming

- `AppColors` holds the colour tokens (text, background, status colours, role colours) in light and dark
  sets; `Dimens` holds spacing, corner radius and the minimum touch target.
- `CheckInTheme` picks light or dark `AppColors` and maps them onto a Material 3 colour scheme.
- `RoleTheme(role)` swaps in `colors.forFlow(role)`: teal for older adult, purple for family, blue for
  hospital and orange for neighbour. `AppNavHost` wraps every flow destination in it via `themed<Route>(role)`.
- Components read `AppTheme.colors` (a `CompositionLocal`). **Never use a fixed teal `primary` inside a
  component.**

---

## 5. Testing the presentation layer

Test sources live under `src/test/kotlin`, `src/sharedTest/kotlin` and (via source sets) `androidTest`.

| Suite | Location | What it checks |
|---|---|---|
| ViewModel unit tests | `src/test/.../viewmodel`, fakes in `src/test/.../fakes/FakeStore.kt` | State changes and emitted events, without any navigation |
| Screen tests (Robolectric) | `src/test/.../screen/ScreenContentTest.kt`, `designsystem/RoleThemeTest.kt` | Stateless `XContent` rendering and theming |
| UI flows | `src/sharedTest/.../flows` | Each role's flow end to end, plus navigation; compiled into both `test` (Robolectric, counts for Kover) and `androidTest` (emulator, JaCoCo, ATF checks via `enableAccessibilityChecks()`). Landscape: `src/test/.../flows/LandscapeFlowTest.kt` |
| Robots | `src/sharedTest/.../robots` | Page objects; `Robot.kt` holds the shared finders and actions |

Gate: UI tests alone must cover ≥ 80% of `feature.**`, `designsystem.**` and `navigation.**`
(`./gradlew uiCoverageVerify`; report in `build/reports/jacoco/uiCoverageReport`).

---

## 6. Adding a screen

1. Specify it in [`docs/screens.md`](../../docs/screens.md) first, and build the same screen on iOS.
2. Create `feature/<flow>/<screen>/` with `XScreen.kt` (`XScreen` + stateless `XContent`), `XUiState.kt`
   and `XViewModel.kt` extending `FlowViewModel<XUiState, Event>`.
3. Add a `@Serializable` route to `Routes`, and register it in `AppNavHost` with `themed<Route>(role)`,
   mapping its events onto the back stack.
4. Add a `makeX` factory to `AppContainer`. It must not take navigation callbacks.
5. Build the screen from `FlowScreen` and existing components, and give every control its test tag.
6. Put its `@Preview` in [`previews/Previews.kt`](src/main/java/uk/checkinsos/app/previews/Previews.kt), then
   add ViewModel tests, a `XContent` screen test, and a robot and flow test.
