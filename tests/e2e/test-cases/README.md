# WeKan testRigor browser smoke cases

The primary label is `wekan-phase4-primary`. The cases exercise a deployed WeKan instance from the browser:

- `wekan-first-private-board` creates a private board, a list, and a card, then signs in again and finds the saved card in its list.
- `wekan-card-archive-and-restore` archives one card, verifies that the neighboring card stays active after signing in again, and restores the archived card to its original list. It reloads the board to verify that both cards are active.
- `T03 Private board member receives a live comment` checks that an invited colleague can accept a private-board invitation and that the owner receives the colleague's comment without refreshing the open card.
- `T04 WeKan JSON export restores a distinct board` imports the browser's own download and checks that a distinct board retains its card, comment, and completed checklist item.
- `T05 Card attachment downloads after reload` uploads a synthetic text file and checks its filename and contents after downloading it from the reopened card.

The `GUIDE` cases demonstrate how testRigor can exercise core WeKan workflows. They intentionally overlap native coverage. P0 and P1 describe the demonstration suite's priorities:

- `GUIDE-01 Sign-in protects a private workspace` (P0) rejects an incorrect password, pairs it with a successful sign-in, then checks that the saved private-board URL exposes no card or list after sign-out.
- `GUIDE-02 Move a card through the workflow` (P0) moves a card into another list and checks its destination and description after reload, while its neighboring card stays in the original list.
- `GUIDE-03 Checklist progress survives reopening` (P1) checks partial completion, verifies the saved item states on the board card after reload, reopens the card, completes the checklist, and reverses one item to restore partial progress. It uses visual recognition for WeKan's custom checklist squares and the restored item states; explicit percentage assertions also check each progress transition.
- `GUIDE-04 Find cards and recover the full board` (P1) checks a matching text filter, a no-match result, and recovery of both accessible cards after clearing the filter. Visual assertions distinguish each opened card window's exact heading from the background board tiles; desktop card windows do not require URL navigation.
- `GUIDE-05 Read-only collaborator receives owner updates` (P1) uses two independent browser sessions. A read-only member sees the owner's live description update and retains read-only controls after reload. This demonstrates UI permissions; it does not replace native tests of server-side write rejection.

All guides have the `wekan-guide` label and an individual `wekan-guide-01` through `wekan-guide-05` label. Their priority labels are `wekan-p0` and `wekan-p1`. The primary label selects the original five cases and all five guides together.

Use a dedicated disposable WeKan fixture with local registration enabled and the English desktop UI. Each case generates its own synthetic account, board, list, and cards. Each CI job starts a fresh fixture; cleanup stops its processes and GitHub disposes of the job VM. For local reuse, use the installer's reset command after the suite reaches a terminal state. Registration can create an administrator when run on an empty database.

Enable `WITH_API=true` on this fixture for the board Export and Import controls. T03 uses separate Chrome sessions and accepts the in-app invitation. T05 expects a FILE Test Data entry named `wekan-e2e-attachment-fixture` containing [wekan-attachment-probe.txt](../fixtures/wekan-attachment-probe.txt).

The testRigor CLI expects `test-cases/*.yaml` and `rules/*.txt` relative to `tests/e2e`. Supply the target URL through the run configuration. Use an authorized suite and run with the shared label for branch verification. Capture synchronous JUnit and match all ten case and flow results to the exact remote run. Store service credentials and run evidence outside the repository.
