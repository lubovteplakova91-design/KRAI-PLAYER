# KRAI PLAYER — FINAL 286 ACCEPTANCE REPORT (interim audit snapshot)

**Snapshot date:** 2026-12-17  
**Audited source baseline:** `KRAI-PLAYER` @ `210bdb5230d41a14aa0f49fd4738a2e7c1b3d8e5`  
**Candidate branch:** `audit-repair-20261217`  
**Candidate head at snapshot:** `e1d9eb1f03f54e505c33d031fe5507d84c0a9a9b`  
**Draft PR:** [#5](https://github.com/lubovteplakova91-design/KRAI-PLAYER/pull/5)  
**Master specification:** v2.0, `KRAI_MASTER_SPECIFICATION.md`

> This is an interim evidence-based snapshot, not a declaration of completion. The original 286 requirement IDs and wording are retained. No requirement is marked DONE: mocked tests, static inspection, CI, packaging, and successful startup do not establish physical Windows 11 acceptance.

## 1. Candidate status totals

| Status | Count |
|---|---:|
| DONE | 0 |
| PARTIAL | 225 |
| BROKEN | 5 |
| MISSING | 39 |
| UNVERIFIED | 17 |
| **Total** | **286** |

These are candidate statuses taken from the post-foundation tracker matrix. The historical baseline audit report has a separate snapshot: PARTIAL 222, NOT IMPLEMENTED 41, FAILED 6, NOT TESTED 17, VERIFIED 0, IMPLEMENTED 0. The two snapshots must not be added together or conflated.

## 2. Scope and evidence boundaries

- Repository and all eight existing branches were enumerated. The baseline, documentation, release candidate, audio repair, bootstrap and implementation-foundation histories were inspected.
- The release candidate contains a canonical `krai_player/core` + `krai_player/ui` package, online provider adapters, expanded tests, and Windows packaging workflows. Root-level modules were retained; this audit branch is based on the release candidate rather than replacing it with the baseline.
- Existing PR-check workflow on the candidate had successful earlier runs; Windows build failures were recorded in the tracker. A newer Windows build was in progress at the time of this snapshot. No new run is called successful until it finishes.
- Audius adapter was corrected to send a configured application key in the documented `x-api-key` header and to accept explicitly recognized versioned CC license identifiers. Regression assertions were added.
- Video fullscreen code now sets the native surface to the full client rectangle of its actual parent page and logs main HWND, video HWND, LibVLC binding, geometry, monitor geometry, DPR and DPI, plus LibVLC vout state. This is diagnostic hardening and a geometry correction; it does **not** prove that the reported half-screen defect is fully resolved.
- Existing online provider tests use mocked responses. They do not prove that live APIs currently return results or that the resulting stream plays on a real device.
- Physical Windows 11 x64 validation of visible video frames, audio output, Windows endpoint volume/mute, multiple monitors and DPI remains outstanding.
- The GitHub Actions Windows workflow performs compile, pytest, frozen build, installer install/launch/uninstall and artifact upload when it runs on its configured release branch. The current audit branch has not yet produced a final installer artifact.

## 3. Critical defects and current disposition

### VID fullscreen

**Status: UNVERIFIED / unresolved pending runtime evidence.** The current code keeps one native VideoSurface child HWND and avoids reparenting it into a second fullscreen window. The geometry path is now explicitly parent-client-relative and diagnostics are logged. A test asserts a 1920×1080 parent rectangle is assigned to the surface. This only tests the Qt geometry contract; it does not prove that LibVLC paints visible frames across the full monitor. Root cause cannot honestly be declared established until logs and frame evidence are collected on Windows 11.

### ONL online search

**Status: PARTIAL.** The UI has a separate «Онлайн-музыка» page, background worker, provider-specific adapters and a shared LibVLC URL playback path. Audius application authentication and versioned license normalization were corrected. The current strict license/access filters may legitimately produce no playable results for some queries; Jamendo requires a client ID and SoundCloud requires application credentials. Internet Archive and Audius provide public read access subject to their current service policies. Live query, playback, queue and source-failure behavior still require external integration verification. No API credentials are fabricated.

## 4. Per-requirement matrix

The status column is the current candidate tracker status; baseline status is preserved separately. Files, tests/evidence and remaining work are copied from the existing per-ID tracker. The exact requirement wording is from Master Specification v2.0.

| ID | Original requirement | Candidate status | Baseline audit status | Candidate files | Existing test/evidence | Remaining work |
|---|---|---|---|---|---|---|
| PRJ-001 | Название приложения — KRAI PLAYER. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-002 | Целевая ОС — Windows 11 x64. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-003 | Объединённый музыкальный и видеопроигрыватель с отдельным онлайн-модулем. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-004 | Сохранить существующие подтверждённо работающие возможности; не начинать переписывание без доказанной причины. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-005 | Музыкальная, видеоподсистема и онлайн-источники должны быть логически разделены, но согласованно управлять воспроизведением. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-006 | Единое достоверное состояние текущего воспроизведения и очереди; не должно быть нескольких конфликтующих источников истины. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-007 | Каждое требование имеет уникальный ID и постоянную запись в репозитории. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-008 | Каждое изменение сопровождается файлами, причиной, тестом, результатом, commit SHA и номером сборки. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-009 | Наличие кнопки, класса, метода или успешной компиляции не считается доказательством работы. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-010 | Не объявлять непроверенные функции готовыми; Windows 11 и физическое устройство отмечать отдельно. | UNVERIFIED | NOT TESTED | README.md; main.py; repository tree | TST-OPS-* pending | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| PRJ-011 | Сохранять исходные музыкальные и видеофайлы при операциях с библиотекой и очередями. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| PRJ-012 | Исходный проект не заменять экспериментальными ветками без ревью и приёмки. | PARTIAL | PARTIAL | README.md; main.py; repository tree | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-001 | Play запускает выбранную композицию. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-002 | Pause ставит текущую композицию на паузу. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-003 | Продолжение возобновляет ту же композицию с текущей позиции. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-004 | Stop останавливает воспроизведение и корректно освобождает/сбрасывает состояние. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-005 | Next переключает на следующий элемент действующей очереди. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-006 | Previous переключает на предыдущий элемент действующей очереди. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-007 | Перемотка изменяет реальную позицию LibVLC. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-008 | Автопереход при окончании трека срабатывает ровно один раз. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-009 | Ручной переход и автоматический переход используют согласованную очередь. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-010 | Play Selected запускает именно выбранную композицию. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-011 | Play All запускает все элементы текущего списка воспроизведения в его порядке. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-012 | Shuffle выбирает случайный следующий трек, не выбирая тот же трек подряд при наличии альтернатив. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-013 | Repeat поддерживает Off, Repeat One и Repeat All. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-014 | Нельзя запускать второй неконтролируемый аудиопоток для той же композиции. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-015 | Ошибки LibVLC не должны оставлять движок в зависшем или ложном состоянии. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-016 | Смена композиции не должна самопроизвольно сбрасывать её позицию или состояние. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-017 | Смена вкладки и режима окна не должна неожиданно перезапускать музыкальный файл. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-018 | Громкость KRAI двусторонне синхронизируется с master volume Windows. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-019 | Изменение системной громкости извне обновляет ползунок KRAI. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-020 | Изменение громкости в KRAI обновляет реальную системную громкость. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-021 | Числовой индикатор показывает фактическую громкость, а не только значение виджета. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-022 | Ползунок, число и Windows endpoint не рассинхронизируются. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-023 | Системные Volume Up/Down/Mute работают и отражаются в KRAI. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-024 | Синхронизация работает, когда окно свёрнуто или не в фокусе. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-025 | Громкость сохраняется и корректно восстанавливается после перезапуска. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-026 | Начальная громкость не должна неожиданно выставляться на 80–125%; допустимое безопасное значение и политика восстановления документируются. | PARTIAL | PARTIAL | krai_player/core/constants.py; krai_player/core/database.py; krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VOL-001 pending latest CI; Windows endpoint test pending | Verify actual Windows endpoint behavior and existing-user migration policy. \| |
| AUD-027 | Шаг клавиатурного изменения громкости — около 2% за нажатие; повтор при удержании предсказуем. | PARTIAL | PARTIAL | krai_player/core/constants.py; krai_player/ui/main_window.py | TST-KEY-001 pending latest CI; MAN-AUD-01 pending | Verify physical key repeat and hardware media/volume keys on Windows 11. \| |
| AUD-028 | Диапазон громкости строго ограничен 0–100%. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-029 | Не должно быть двойного ослабления/усиления при совместной настройке Windows и LibVLC. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-030 | Mute меняет фактический mute-state и корректно восстанавливает звук. | BROKEN | FAILED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Синхронизировать mute с Windows endpoint. \| |
| AUD-031 | Space одним нажатием переключает Play/Pause. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-032 | Auto-repeat Space отключён: удержание не создаёт серию переключений. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-033 | Отпускание Space само по себе не меняет состояние воспроизведения. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-034 | Space не активирует случайные кнопки, поля ввода или элементы интерфейса. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-035 | Защита от двойной обработки Space между Qt shortcut и native HWND. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-036 | N — следующий трек. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Добавить N. \| |
| AUD-037 | P — предыдущий трек. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Добавить P. \| |
| AUD-038 | Ctrl+M — Mini Player. | PARTIAL | PARTIAL | krai_player/ui/main_window.py | TST-KEY-001 pending latest CI; MAN-AUD-01 pending | Verify shortcut in normal, compact and fullscreen focus states. \| |
| AUD-039 | Ctrl+O — открыть файл. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Добавить Ctrl+O. \| |
| AUD-040 | Аппаратная Play/Pause мультимедийной клавиатуры управляет общим движком. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| AUD-041 | Аппаратная Next Track управляет общей очередью. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| AUD-042 | Аппаратная Previous Track управляет общей очередью. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-043 | Аппаратные Volume Up/Down/Mute синхронизируются с Windows и KRAI. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-044 | Настраиваемые сочетания клавиш можно редактировать и сохранять. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Добавить редактор горячих клавиш и сохранение. \| |
| AUD-045 | Редактор горячих клавиш обнаруживает пустые, повторяющиеся и зарезервированные сочетания. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Добавить проверку конфликтов и зарезервированных сочетаний. \| |
| AUD-046 | Ползунок перемотки отображает реальное положение движка. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-047 | Во время ручного перетаскивания таймер не перетирает выбранную позицию. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-048 | Состояние seek не должно конфликтовать между музыкальным и видео-ползунком. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-049 | Прошедшее время отображается корректно. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-050 | Нажатие на время переключает его на оставшееся время. | PARTIAL | PARTIAL | krai_player/ui/widgets.py; krai_player/ui/main_window.py; krai_player/core/database.py | TST-TIME pending latest CI; MAN-AUD-02 pending | Verify click behavior during playback and after restart on Windows 11. \| |
| AUD-051 | Оставшееся время отображается со знаком минус. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-052 | Переключение формата времени работает в основном окне, fullscreen и Mini Player. | PARTIAL | PARTIAL | krai_player/ui/main_window.py; krai_player/ui/widgets.py | TST-TIME pending latest CI; MAN-AUD-02 pending | Verify the toggle in compact mode on Windows 11. \| |
| AUD-053 | Кроссфейд плавно уменьшает громкость предыдущей композиции. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-054 | Кроссфейд плавно вводит следующую композицию. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-055 | Кроссфейд не создаёт щелчков, треска или резкого скачка громкости. | UNVERIFIED | NOT TESTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| AUD-056 | Кроссфейд не оставляет лишние или неосвобождённые аудиопотоки. | UNVERIFIED | NOT TESTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| AUD-057 | Кроссфейд одинаково корректен для ручного и автоматического перехода. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-058 | 10-полосный эквалайзер реально меняет звук через аудиодвижок. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-059 | Preamp имеет реальный диапазон, отображение и применение к звуку. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-060 | Встроенные пресеты: Flat, Bass, Rock, Pop, Jazz, Classical, Electronic, Hip-Hop, R&B, Vocal, Dance, Reggae, Podcast. | PARTIAL | PARTIAL | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-EQ pending latest CI; MAN-AUD-02 listening test pending | Confirm audible DSP response for each preset on Windows 11. \| |
| AUD-061 | Переключение пресета применяет DSP-параметры, а не только визуально перемещает ползунки. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-062 | Пользовательские настройки эквалайзера можно сохранить, выбрать и удалить. | PARTIAL | PARTIAL | krai_player/core/database.py; krai_player/ui/main_window.py | TST-EQ pending latest CI; manual persistence test pending | Verify restart persistence and UI confirmation flows on Windows 11. \| |
| AUD-063 | Настройки эквалайзера и Preamp восстанавливаются после перезапуска. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-064 | Добавление одного или нескольких музыкальных файлов. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-065 | Добавление папки с музыкой и рекурсивное сканирование. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-066 | Drag-and-drop файлов и папок из Explorer. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-067 | Защита медиатеки и плейлистов от дубликатов. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-068 | Показывать название, исполнителя, альбом и длительность там, где метаданные доступны. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-069 | Сортировка музыкальной библиотеки по дате. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-070 | Сортировка по исполнителю. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-071 | Сортировка по названию. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-072 | Сортировка по длительности сохраняется, если предусмотрена текущим UI. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-073 | Подсветка текущей строки соответствует фактически звучащему треку, а не только выбору мышью. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-074 | Подсветка перемещается при Next/Previous, Shuffle и автопереходе. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-075 | Очистка текущего списка не удаляет файлы с диска и не стирает библиотеку. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-076 | Сохранённые плейлисты переживают перезапуск приложения. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-077 | Обложка извлекается из MP3 APIC. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-078 | Обложка извлекается из M4A/MP4 covr. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-079 | Обложка извлекается из FLAC. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-080 | Обложка извлекается из OGG/Vorbis. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| AUD-081 | Обложка извлекается из OPUS. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| AUD-082 | Обложка извлекается из WMA/ASF. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| AUD-083 | Ищутся sidecar cover.jpg, folder.jpg, front.jpg и album.jpg, а также файл с именем композиции. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-084 | Миниатюра обложки имеет размер 62×62 px. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-085 | Высота строки музыкального списка — 84 px. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-086 | Изображения сохраняют пропорции и не растягиваются. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-087 | Если обложки нет, показывается логотип KRAI; пустые квадраты и случайные обложки запрещены. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-088 | Позиция текущей композиции сохраняется для каждого файла. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-089 | При повторном открытии предлагается продолжить или начать сначала согласно настройке. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-090 | Позиция и состояние сохраняются при переходе между разделами. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-091 | Mini Player включается/выключается горячей клавишей Ctrl+M. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-092 | Mini Player остаётся компактным и показывает текущую композицию. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-093 | Mini Player управляет Play/Pause, Next и Previous через тот же движок. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-094 | Mini Player управляет фактической громкостью и отображает её. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-095 | Mini Player поддерживает перемотку и переключение прошедшего/оставшегося времени. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-096 | Mini Player и главное окно используют одно состояние воспроизведения. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-097 | Проверить реальные кодеки MP3, FLAC, WAV, WMA, AAC, M4A, OGG, OPUS, AIFF, APE, ALAC, WV, MIDI, MOD, XM и IT. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| AUD-098 | Проверить видеоконтейнеры/кодеки, заявленные LibVLC, реальными тестовыми файлами. | PARTIAL | PARTIAL | main_window.py; engine.py; audio_visualizer.py; metadata.py; database.py | TST-AUD-* pending; base CI не дошёл до тестов | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-001 | Spectrum показывает частотные столбцы, полученные из реального звучащего сигнала. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-002 | Bass Pulse реагирует на реальную энергию низких частот и басовые удары. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-003 | Liquid Waves использует реальные аудиоданные для изменения поверхности/волны. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-004 | Сохранить все существующие режимы и эффекты; новые не заменяют старые. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-005 | Визуализатор получает сигнал фактически воспроизводимой композиции. | UNVERIFIED | NOT TESTED | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| VIS-006 | FFT-разделение низких, средних и высоких частот. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-007 | 32 частотные полосы, если сохраняется утверждённая WASAPI/FFT-конфигурация. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-008 | Частотный диапазон 35 Гц–17 кГц, если сохраняется утверждённая конфигурация. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-009 | Отдельная оценка басовой энергии и атаки музыкальных акцентов. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-010 | Сглаживание амплитуды, плавный подъём и спад. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-011 | Удержание пиков с плавным спадом. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-012 | Нет случайной автономной анимации, выдаваемой за реакцию на музыку. | PARTIAL | PARTIAL | krai_player/core/audio_visualizer.py; krai_player/ui/widgets.py; krai_player/ui/main_window.py | TST-VIS-012 added; Windows WASAPI/audio/video runtime pending | Проверить на Windows 11 воспроизведение audio/video и подтвердить остановку спектра/анимации. \| |
| VIS-013 | При паузе захват/обработка аудиоданных останавливается по утверждённой политике. | PARTIAL | PARTIAL | krai_player/core/audio_visualizer.py; krai_player/core/engine.py | TST-VIS-001 pending latest CI; MAN-VIS-01 pending | Verify real WASAPI device stop/restart and no orphan threads on Windows 11. \| |
| VIS-014 | При Stop, mute policy и освобождении движка ресурсы захвата корректно закрываются. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-015 | После Resume визуализатор вновь получает сигнал без зависшего потока. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-016 | Целевая плавность отрисовки — около 60 FPS; измерить реальную частоту кадров и обновления данных отдельно. | UNVERIFIED | NOT TESTED | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| VIS-017 | Полноэкранный визуализатор занимает весь экран активного монитора. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-018 | Нет старого размера, чёрных/серых прямоугольников, обрезания или неиспользуемых областей. | UNVERIFIED | NOT TESTED | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| VIS-019 | Изменение разрешения, DPI и размеров окна не ломает раскладку. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-020 | Переключение Spectrum/Bass Pulse/Liquid Waves работает во время воспроизведения. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-021 | Выход из fullscreen по Esc возвращает исходное окно и размер визуализатора. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-022 | Повторный вход и выход из fullscreen работает многократно. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-023 | Отдельная кнопка fullscreen работает. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-024 | Двойной щелчок по визуализатору открывает и закрывает fullscreen. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-025 | Название композиции расположено небольшим текстом в верхнем правом углу. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-026 | В overlay визуализатора показывается только название композиции, без исполнителя. | PARTIAL | PARTIAL | krai_player/ui/main_window.py | TST-VIS-002 pending latest CI; MAN-VIS-01 pending | Verify actual visual appearance on target resolutions/DPI. \| |
| VIS-027 | Название без рамки и массивной панели, не перекрывает анимацию. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-028 | Название не обрезается при длинных строках и разных разрешениях. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-029 | Now-playing overlay музыкального визуализатора не переносится на видеоплеер. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-030 | Темы Silver, Blue, Purple, Red и Emerald доступны. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-031 | Основное направление — Silver Apple Glass. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-032 | Проверить предусмотренные 10 палитр и их сохранение. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-033 | Размер визуализатора регулируется ползунком. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-034 | Размер сохраняется после перезапуска и восстанавливается без скачков. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-035 | Старые визуальные эффекты остаются доступны после изменений. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-036 | WASAPI/loopback либо иной выбранный способ захвата не создаёт конфликт с LibVLC и не дублирует аудиовывод. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VIS-037 | Сценарий Music→Visualizer fullscreen→Esc→Video→Music не теряет аудиоданные и состояние. | PARTIAL | PARTIAL | audio_visualizer.py; widgets.py; main_window.py | TST-VIS-* pending; нужен runtime audio | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-001 | Обычное воспроизведение видео в выделенной VideoSurface. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-002 | Double-click по видео включает fullscreen. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-003 | Отдельная кнопка включает fullscreen. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-004 | Повторный double-click и Esc возвращают обычный режим. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-005 | Видео занимает всю полезную площадь экрана с корректной геометрией. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-006 | Сохраняются пропорции видео. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-007 | Нет чёрного экрана при работающем звуке и нет пустой половины экрана. | UNVERIFIED | NOT TESTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| VID-008 | Не создаётся второе/дублирующее окно видеовывода. | UNVERIFIED | NOT TESTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| VID-009 | Повторные переходы fullscreen↔windowed не теряют изображение. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-010 | Панель fullscreen скрыта во время обычного воспроизведения. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-011 | Панель появляется при наведении/движении мыши в нижней части экрана. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-012 | Панель плавно скрывается после прекращения активности указателя. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-013 | Панель не закрывает значимую часть изображения. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-014 | Панель содержит Play/Pause. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-015 | Панель содержит Next/Previous при наличии очереди. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-016 | Панель содержит перемотку и прошедшее/полное время. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-017 | Панель содержит громкость и fullscreen control. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-018 | Выбор аудиодорожки. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-019 | Отображение доступных языков аудио. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-020 | Включение и отключение субтитров. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-021 | Выбор доступных дорожек субтитров и языков. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-022 | Загрузка внешних SRT. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-023 | Загрузка внешних ASS/SSA и иных поддержанных LibVLC subtitle formats. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-024 | Регулировка скорости воспроизведения. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-025 | Повтор фрагмента A–B. | PARTIAL | PARTIAL | krai_player/ui/main_window.py | TST-VID pending; manual loop test pending | Verify repeated seek accuracy and boundary behavior with real video. \| |
| VID-026 | Покадровый переход. | PARTIAL | PARTIAL | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VID-API pending; manual frame test pending | Verify one-frame advance and paused state with actual codecs. \| |
| VID-027 | Снимок текущего кадра. | PARTIAL | PARTIAL | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VID-API pending; manual snapshot test pending | Verify saved file content and resolution on Windows 11. \| |
| VID-028 | Настройка яркости. | PARTIAL | PARTIAL | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VID-API pending; manual picture test pending | Verify adjustment scale and visible effect on Windows 11. \| |
| VID-029 | Настройка контрастности. | PARTIAL | PARTIAL | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VID-API pending; manual picture test pending | Verify adjustment scale and visible effect on Windows 11. \| |
| VID-030 | Настройка насыщенности. | PARTIAL | PARTIAL | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VID-API pending; manual picture test pending | Verify adjustment scale and visible effect on Windows 11. \| |
| VID-031 | Изменение соотношения сторон. | PARTIAL | PARTIAL | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VID-API pending; manual aspect test pending | Verify LibVLC behavior across sources and restore default. \| |
| VID-032 | Режимы масштабирования/zoom. | PARTIAL | PARTIAL | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VID-API pending; manual zoom test pending | Verify visual crop/fit behavior on Windows 11. \| |
| VID-033 | Контекстное меню открывается правой кнопкой на видео. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-034 | Контекстное меню управляет аудиодорожками и языком. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-035 | Контекстное меню управляет субтитрами и языком. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-036 | Контекстное меню загружает внешние субтитры. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-037 | Контекстное меню управляет скоростью. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-038 | Контекстное меню управляет aspect ratio и масштабом. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-039 | Контекстное меню включает/выключает fullscreen. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-040 | Позиция просмотра сохраняется для каждого видео. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-041 | Повторное открытие предлагает продолжить или начать сначала. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-042 | Позиция сохраняется при закрытии приложения. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-043 | Автоматическое воспроизведение следующей серии. | PARTIAL | PARTIAL | krai_player/ui/main_window.py | TST-QUEUE pending; manual episode queue test pending | Verify folder/episode queue construction and end-of-file transition on Windows 11. \| |
| VID-044 | Следующая серия определяется по имени/естественной сортировке и структуре папки. | PARTIAL | PARTIAL | krai_player/ui/main_window.py | TST-QUEUE pending; manual folder sort test pending | Verify common episode numbering patterns and multi-season folders. \| |
| VID-045 | Автопереход можно отключить настройкой. | PARTIAL | PARTIAL | krai_player/core/database.py; krai_player/ui/main_window.py | TST-SETTINGS pending; manual toggle test pending | Verify the toggle after restart and when queue ends. \| |
| VID-046 | Позиция каждой серии хранится отдельно. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-047 | Проверить отсутствие RTSS Overlay и артефактов внутри плеера. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-048 | В итоговом EXE проверить экспорт RTSSHooksCompatibility=0x00000000. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-049 | VideoSurface использует ожидаемый нативный HWND. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-050 | Проверить internalWinId(), winId() и точное соответствие handle видеоповерхности. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-051 | LibVLC set_hwnd привязан к актуальной VideoSurface, а не к старому окну. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-052 | Проверить фактическую видимость видеокадров; get_hwnd/has_vout сами по себе не считаются доказательством. | UNVERIFIED | NOT TESTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| VID-053 | Проверить WA_NativeWindow. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-054 | Проверить необходимость и безопасность WA_DontCreateNativeAncestors. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| VID-055 | Проверить WS_CLIPCHILDREN и clipping нативного child HWND. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| VID-056 | Отследить WinIdChange и жизненный цикл нативной поверхности. | MISSING | NOT IMPLEMENTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| VID-057 | Проверить DPI, масштаб Windows и геометрию VideoSurface. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-058 | Отложенные rebind-таймеры отменяются или защищены generation/state token при смене режима. | PARTIAL | FAILED | krai_player/ui/main_window.py; krai_player/core/engine.py | TST-VID-LIFECYCLE added; Windows HWND/frame runtime pending | Пройти реальные переключения окон/мониторов и подтвердить HWND/кадры на Windows 11. \| |
| VID-059 | _reattach_video_output не может вернуть старый HWND после переключения в fullscreen. | PARTIAL | PARTIAL | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Закрыть оставшиеся критерии и добавить regression test. \| |
| VID-060 | Перепривязка имеет проверяемый результат и rollback при ошибке. | PARTIAL | NOT IMPLEMENTED | krai_player/core/engine.py; krai_player/ui/main_window.py | TST-VID-LIFECYCLE added; physical HWND/frame verification pending | Проверить SetVideoOutput на целевом Windows 11 и получить наблюдаемое подтверждение кадра. \| |
| VID-061 | Сбор кадров/скриншот или иное наблюдаемое подтверждение изображения доступно для runtime-проверки. | UNVERIFIED | NOT TESTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| VID-062 | Исправления видеовывода не изменяют аудиодвижок, crossfade, EQ и визуализатор без доказанной зависимости. | UNVERIFIED | NOT TESTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| VID-063 | Видео fullscreen не показывает музыкальный now-playing overlay. | UNVERIFIED | NOT TESTED | main_window.py; engine.py | TST-VID-* pending; нужен захват реальных кадров/HWND | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| ONL-001 | Отдельная вкладка Онлайн-музыка. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-002 | Поиск по названию композиции. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-003 | Поиск по исполнителю. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-004 | Отдельный адаптер Jamendo с соблюдением актуальных API/лицензий. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-005 | Отдельный адаптер SoundCloud с соблюдением актуальных API/лицензий. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-006 | Отдельный адаптер Internet Archive. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-007 | Отдельный адаптер Audius с соблюдением актуальных API/лицензий. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-008 | Бесплатное воспроизведение без подписки, оплаты или пробного периода. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-009 | Показываются только потоки, которые источник и лицензия разрешают встроенно воспроизводить. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-010 | Не скачивать аудиофайлы как пользовательскую функцию; воспроизводить stream внутри KRAI. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-011 | Результат показывает название и исполнителя. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-012 | Результат показывает обложку, если источник предоставляет её. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-013 | Результат показывает длительность, если доступна. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-014 | Результат можно запустить прямо в KRAI. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-015 | Результат можно добавить в очередь. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-016 | Next/Previous и Play/Pause используют общий механизм очереди. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-017 | Поток фактически поступает в общий LibVLC playback engine. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-018 | Онлайн-музыка использует общую громкость Windows/KRAI. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-019 | Онлайн-музыка использует тот же эквалайзер. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-020 | Онлайн-музыка использует визуализатор реального потока. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-021 | Отображается актуальный онлайн-трек и состояние загрузки/ошибки. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-022 | Обработка сетевых ошибок, таймаутов и недоступных потоков. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-023 | Быстрый старт потока и предсказуемая задержка; измерять, а не обещать. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-024 | Лицензия/разрешение на воспроизведение сохраняется вместе с метаданными результата. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-025 | Не подменять полноценный stream playback одной поисковой формой или настройками. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| ONL-026 | Очередь online/local переходов не создаёт второй независимый audio engine. | MISSING | NOT IMPLEMENTED | — (в исходной ветке онлайн-адаптер не обнаружен) | TST-ONL-* pending; baseline-адаптера нет | Спроектировать и реализовать после проверки зависимостей/лицензий. \| |
| UI-001 | Основной стиль KRAI Premium Silver / Apple Glass. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-002 | Серебристые стеклянные панели и визуальная глубина. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-003 | Округлые металлические кнопки с двойной окантовкой. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-004 | Текст и элементы управления имеют достаточный контраст. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-005 | Иконки выглядят единообразно и не являются случайными placeholder-символами. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-006 | Не показывать пустые прямоугольники подсказок и пустые медиа-заглушки. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-007 | Темы Silver, Blue, Purple, Red и Emerald. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-008 | Поддержать все согласованные 10 палитр и градиенты. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-009 | Настройка прозрачности 10–100%, если применяется к главному интерфейсу. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-010 | Настройки внешнего вида сохраняются после перезапуска. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-011 | Структура разделов: Music, Video, Settings, Playlists. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-012 | Удалить Home и старые карточки видеотеки только если они не являются необходимой утверждённой функцией. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-013 | В настройках указан разработчик «Иван Комиксов». | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-014 | Масштаб интерфейса и DPI сохраняют читабельность. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-015 | Ключевые элементы корректно адаптируются при смене размера окна. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| UI-016 | Стиль визуализатора и оформления не меняется непреднамеренно при исправлении HWND. | PARTIAL | PARTIAL | theme.py; main_window.py; widgets.py | TST-UI-* pending; визуальная проверка | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-001 | Целевой выпуск — Windows 11 x64. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-002 | В установщик включён Python runtime; пользователю не требуется ставить Python. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-003 | В комплект включён VLC 3.0.21 x64 runtime или утверждённая версия. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-004 | Включены LibVLC DLL и каталог plugins. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-005 | Включены необходимые PySide6, Mutagen, NumPy, SoundCard, pycaw/comtypes и другие зависимости. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-006 | PyInstaller собирает приложение с ресурсами и hidden imports. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-007 | Inno Setup создаёт единый KRAI_Setup.exe. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-008 | Установка не требует отдельной установки VLC. | UNVERIFIED | NOT TESTED | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| BLD-009 | Установка не требует доступа в интернет на целевом ПК. | UNVERIFIED | NOT TESTED | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| BLD-010 | Проверить VC++ Redistributable и его установку при необходимости. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-011 | Проверить пути ресурсов и DLL в installed layout, не только в dist. | BROKEN | FAILED | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Согласовать путь Inno script: build.ps1 ждёт installer/KRAI_Setup.iss, baseline содержит только root KRAI_Setup.iss. \| |
| BLD-012 | Проверить ассоциации файлов и ярлыки, если включены. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-013 | RTSS export проверяется в итоговом PE EXE, не только в bootloader. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-014 | Сборка выполняет compileall и реальные automated tests. | BROKEN | FAILED | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Добавить pytest в test dependencies, исправить package/import layout и тест ожидания main.KraiPlayer. \| |
| BLD-015 | Frozen EXE проходит startup smoke test после упаковки VLC и ресурсов. | PARTIAL | PARTIAL | main.py; build_windows.ps1; .github/workflows/windows-build.yml | Latest Windows CI pending; earlier offline build 49824621659 predates smoke-test | Run it in the latest offline build and confirm Qt + bundled LibVLC startup. \| |
| BLD-016 | Installer проходит установку, запуск и удаление на чистой Windows 11 x64. | UNVERIFIED | NOT TESTED | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| BLD-017 | Артефакт публикуется только при успешном завершении всех обязательных шагов. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| BLD-018 | Сборка проверяет SHA-256 скачиваемых критических runtime архивов. | PARTIAL | NOT IMPLEMENTED | build_windows.ps1 | TST-BLD-018 pending Windows build #297 | Проверить PowerShell execution на Windows runner, подтвердить официальные sidecar/хеши и успешно выполнить полный offline build. \| |
| BLD-019 | Избежать повторения ошибок pip/pytest, UnicodeEncodeError, Inno Setup URL и неполной загрузки VLC. | BROKEN | FAILED | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | Windows #293 complete success (build/install/launch/uninstall/artifact); #297: 47 tests passed, PowerShell ParserError at build_windows.ps1:40 | Исправить CI/test prerequisites и повторить всю сборку. \| |
| BLD-020 | Сохранять логи и номер сборки/commit SHA; не называть failed/cancelled запуск успешным. | PARTIAL | PARTIAL | requirements.txt; .github/workflows/windows-build.yml; build_windows.ps1; KRAI_Setup.iss | CI-BASE-49809011166: pytest command failed; build skipped | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-001 | Сначала аудит загруженного ZIP/репозитория, затем таблица соответствия. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-002 | Для каждого требования записать файл, класс, метод, commit, test, результат и остаточную работу. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-003 | Статусы только DONE, PARTIAL, BROKEN, MISSING, UNVERIFIED с указанными критериями. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-004 | DONE назначается только после фактического теста acceptance criteria. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-005 | Различать static inspection, automated test, runner smoke test и тест на физической Windows 11. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-006 | Проверять исходную ветку и экспериментальные ветки раздельно. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-007 | Не менять исходную ветку без ревью и согласованной миграции. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-008 | После каждого этапа обновлять tracker, test plan и changelog. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-009 | Сохранять историю требований и не удалять ранее согласованные IDs. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-010 | Регрессионные сценарии Music↔Visualizer↔Video выполняются многократно. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |
| OPS-011 | Проверять отсутствие невидимых окон, дублирующихся таймеров, потоков и аудиоплееров. | UNVERIFIED | NOT TESTED | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| OPS-012 | Проверять физический звук, изображение, системную громкость и реальные кадры на Windows 11 x64. | UNVERIFIED | NOT TESTED | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Добавить воспроизводимый Windows 11 x64 acceptance test. \| |
| OPS-013 | Не массово программировать до предоставления первоначального аудита и архитектурного плана. | BROKEN | FAILED | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Зафиксировать нарушение процесса: экспериментальные edits в repair ветке начались до полного аудита. \| |
| OPS-014 | Выпуск блокируется, пока любые критические IDs остаются BROKEN, MISSING или UNVERIFIED. | PARTIAL | PARTIAL | KRAI_MASTER_SPECIFICATION.md; исходная история Git | TST-OPS-* pending | Закрыть оставшиеся критерии и добавить regression test. \| |

## 5. Outstanding acceptance gates

1. Run the full PR test suite on the latest audit branch head and record exact pass/fail counts.
2. Run the Windows x64 frozen application and Inno Setup pipeline on the audit candidate; verify install, launch, VLC runtime, uninstall and uploaded artifact.
3. Add a live, opt-in online integration run against real providers, recording provider HTTP status, result count, license metadata, stream resolution and playback outcome. Do not substitute fixture data.
4. On Windows 11, capture fullscreen diagnostics for normal mode, fullscreen, repeated transitions, Esc, button, double-click, resolution change, multi-monitor and 100/125/150% DPI. Capture visible frames or test-pattern frame evidence; HWND and `has_vout()` alone are insufficient.
5. Execute manual acceptance plans for audio, Windows volume/mute, visualizer, video, series, online playback, and clean installation.
6. Reconcile all 286 rows individually after evidence is collected. Only then may any status move to DONE.

## 6. Final readiness

**Not 100% complete. Not release-approved.** This report intentionally preserves PARTIAL/BROKEN/MISSING/UNVERIFIED states. The project is in an audit repair branch with a draft PR; the original main branch and release branch have not been merged or rewritten.

**Latest audited change:** `e1d9eb1f03f54e505c33d031fe5507d84c0a9a9b`.  
**Last verified Windows installer:** none for this audit head. Any older artifact belongs to its exact historical commit and must not be presented as this candidate's build.



## Дополнение пользователя: VID fullscreen regression acceptance — 2026-12-17

Это дополнение является уточнением критериев существующих VID-001–VID-063, а не новым требованием и не основанием менять оригинальные ID.

**Фактическая регрессия, сообщённая пользователем:** полноэкранное окно появляется, но видео занимает верхнюю часть экрана, нижняя область серая; полноэкранная панель управления отсутствует.

### Проверенные архитектурные факты
- Приложение использует один `KraiPlaybackEngine.player` и одну native `VideoSurface`; код не должен переносить surface через `setParent()` в отдельное окно.
- `FullscreenWindow` — прозрачный мониторящий overlay, а transport panel — отдельный tool overlay. В нём уже предусмотрены Play/Pause, предыдущий/следующий, seek, время, громкость, Mute и Exit.
- Панель была привязана к `self.geometry()` основного окна сразу после асинхронного `showFullScreen()`. Это потенциально использует ещё не обновлённую оконную геометрию, поэтому панель может оказаться не на всей площади монитора. Это доказанный дефект расчёта целевой геометрии overlay; он сам по себе не доказывает первопричину серой области видеокадра.
- Видеоповерхность ранее сохраняла минимальные/максимальные ограничения размеров оконного режима. Теперь эти ограничения временно снимаются на fullscreen и восстанавливаются при выходе.
- Диагностика расширена размерами main window, central widget, content, stacked pages, video page, VideoSurface, выбранного монитора и DPI.

### Изменения в repair branch
- `krai_player/ui/main_window.py`: полноэкранный overlay теперь позиционируется по геометрии выбранного монитора, а не по потенциально устаревшей геометрии главного окна; позиция пересчитывается после показа; layout hierarchy активируется; ограничения VideoSurface сохраняются и восстанавливаются.
- `tests/test_video_output_lifecycle.py`: добавлены проверки позиционирования панели у нижней границы монитора, удержания панели при наведении и автоматического скрытия вне панели.
- Не добавлялся второй LibVLC player, второй video stream или новый HWND для вывода.

### Статус приёмки
**PARTIAL / UNVERIFIED.** Новые unit tests ещё должны пройти CI. Физическая проверка на Windows 11 x64 + LibVLC 3.0.21, 1920×1080 при 100% DPI и альтернативном DPI не выполнена в этой среде. Не предоставлены реальные скриншоты/записи до и после. Наличие `has_vout=True` и корректная геометрия Qt не доказывают, что VLC действительно отрисовал кадр на всей площади.

### Обязательная ручная матрица
1. 1920×1080, DPI 100%: обычный → fullscreen → обычный.
2. Другой доступный DPI (125% или 150%).
3. Esc, кнопка выхода, double-click.
4. Play/Pause, seek, previous/next, volume, Mute.
5. Наведение на панель не скрывает её; idle скрывает; движение мыши возвращает.
6. Повторный fullscreen; смена файла; закрытие видео; повторное открытие.
7. Второй монитор и смена монитора, если доступны.
8. Снимки/видеозапись до и после с видимой нижней частью кадра и панелью.


## Дополнение: сквозная громкость Windows — обязательная приёмка (2026-12-17)

**Статус: НЕ ПРИНЯТО; AUD-030 остаётся BROKEN.** В `krai_player/ui/main_window.py` обнаружены `WindowsMasterVolume`, 180-мс polling default endpoint, обратное обновление KRAI sliders/labels и запись из KRAI в Windows. В `krai_player/core/constants.py` задан `KEYBOARD_VOLUME_STEP = 2`. В Windows endpoint режиме `on_volume_changed` устанавливает LibVLC volume в 100%, чтобы избежать двойного attenuation.

Однако реализация пока не удовлетворяет всему запросу: `toggle_mute` вызывает только LibVLC mute; Windows endpoint mute не читается/не задаётся этим адаптером. Не найдено подтверждённого механизма сохранения/точного восстановления последнего ненулевого уровня при mute/unmute и переобнаружения endpoint при смене default playback device. Наличие polling и обработчиков не является доказательством отсутствия скачков или feedback loop. Физическая проверка Windows 11 не выполнялась.

Обязательные автоматические проверки: TST-VOL-001..008 — двусторонний round-trip endpoint/UI; external change; точный шаг 2%; mute/unmute с восстановлением; отсутствие echo/скачков; LibVLC gain без двойного attenuation и software fallback; смена/отключение/возврат аудиоустройства; COM failure/degraded state. Обязательная ручная матрица: Windows 11 x64, системный микшер, Quick Settings/Settings, аппаратные volume/mute keys, смена default playback device, воспроизведение и все режимы окна. AUD-018–AUD-030 не переводить в DONE/VERIFIED до прикрепления логов и видеодоказательств с реального Windows 11.


## Дополнительная обязательная задача: синхронизация индикатора текущего аудиотрека (2026-12-17)

**Статус: НЕ ПРИНЯТО / НЕ ПОДТВЕРЖДЕНО.** Не считать дефект исправленным в `audit-repair-20261217`. В `krai_player/ui/main_window.py` уже существует `_sync_music_list_current_track()`, который сопоставляет строки с `engine.current_path` и вызывается после `on_engine_media_loaded()`. Однако в repair-cycle нет отдельного подтверждённого изменения этой логики и нет регрессионных тестов, доказывающих все перечисленные сценарии. Наличие метода и комментариев не является доказательством корректности.

### Обязательное поведение
1. Next: индикатор перемещается только после фактической загрузки/переключения LibVLC на следующий трек.
2. Previous: индикатор перемещается только после фактического переключения LibVLC на предыдущий трек.
3. Выбор строки мышью сам по себе не меняет идентичность реально воспроизводимого трека. Если UI-команда выбора запускает композицию, индикатор меняется после подтверждения её загрузки движком.
4. Естественное завершение и автоматический запуск следующей композиции обновляют индикатор автоматически.
5. Единственный источник истины для playing marker — подтверждённый активный media/path LibVLC (через состояние playback engine), а не QListWidget.currentItem(), выделение, hover или queue_index.
6. Пауза сохраняет индикатор на текущей композиции.
7. Mouse selection и playing marker должны быть независимыми состояниями. Не допускать, чтобы `setCurrentItem()` или обычный mouse selection подменяли источник истины воспроизведения. При этом сохранить существующий дизайн, цвет, форму и размеры белой полоски/индикатора без изменений.

### Обязательные автоматические регрессионные тесты
- `TST-PL-001`: Next — реальный активный LibVLC media/path меняется, playing marker следует за ним.
- `TST-PL-002`: Previous — аналогичная проверка обратного перехода.
- `TST-PL-003`: mouse selection без запуска playback не меняет playing marker и активный LibVLC media.
- `TST-PL-004`: явный запуск выбранной мышью композиции меняет marker только после подтверждения media-loaded/active media.
- `TST-PL-005`: естественное завершение трека и автоматический переход обновляют marker ровно один раз.
- `TST-PL-006`: pause/resume не сбрасывает и не переносит marker.
- `TST-PL-007`: shuffle, repeat, crossfade handoff и быстрые последовательные Next/Previous не создают рассинхронизацию или устаревшие обновления.
- `TST-PL-008`: mouse selection, hover, scroll, перестроение/фильтрация списка и отсутствие текущего трека в видимом списке не подменяют фактический playback state.

Тесты должны использовать управляемый fake/mock LibVLC engine и проверять как активный media/path, так и состояние визуального playing marker; отдельно проверить отсутствие побочных вызовов play при простом выделении строки.

### Целевые файлы реализации и проверки
- `krai_player/ui/main_window.py`: разделить состояние выбранной строки и подтверждённого playing marker; синхронизировать marker из событий/состояния движка после фактической смены media. Не менять QSS/дизайн индикатора.
- `krai_player/core/engine.py`: при необходимости предоставить надёжное событие/идентификатор активной композиции для подтверждения LibVLC handoff, включая crossfade и natural end.
- Новый `tests/test_playlist_playing_indicator.py` (либо эквивалентный отдельный тестовый модуль): реализовать `TST-PL-001..008`.

**Критерий приёмки:** все восемь тестов проходят; ручная проверка Next, Previous, одиночного выделения мышью, запуска выбранной композиции, natural end и pause/resume подтверждает совпадение индикатора с фактически активным треком LibVLC. До этого дефект остаётся открытым и не может быть отмечен DONE/VERIFIED.


## Repair-cycle update — fullscreen empty-layout allocation (2026-12-17)

**Production change:** `krai_player/ui/main_window.py`. The Video page places the native `VideoSurface` above a nested `lists_row` layout with stretch factor 2. Fullscreen hides the library and queue widgets but does not remove that nested layout. The empty layout therefore retains a vertical stretch allocation and can leave a blank/grey band below the video. The fullscreen transition now sets the nested row stretch to zero and gives the available vertical allocation to `VideoSurface`; the original stretch factors are saved and restored on exit. The same original native `VideoSurface`/HWND is retained; no second LibVLC output window is created.

**Regression test:** `tests/test_video_output_lifecycle.py::test_fullscreen_collapses_hidden_list_row_stretch_and_restores_it`. It invokes the production layout helper and verifies the empty list row is collapsed and the original windowed stretch factors are restored.

**Evidence boundary:** this is a source-level root cause and production layout correction, not yet a real Windows 11 playback acceptance. The regression test has not yet been confirmed green on the final candidate commit; the first CI run triggered while successive commits were being pushed was cancelled. No claim is made that the physical grey-band symptom or overlay/HWND z-order is fully resolved until a final Windows run and visible-frame test are recorded.

**Current 286-criterion accounting:** unchanged from the candidate snapshot above (DONE 0, PARTIAL 225, BROKEN 5, MISSING 39, UNVERIFIED 17). This repair cycle does not mark any of the 286 criteria verified.


## Repair-cycle update — playlist marker and Windows Audio mute (2026-12-17)

### Playlist current-track marker

**Production change:** `krai_player/ui/main_window.py`. The local music marker is now kept separate from QListWidget's current/selected row: synchronization no longer calls `setCurrentItem()` or clears the user's current selection. The marker styling is derived from the engine's active media path. A parallel `_sync_online_list_current_track()` matches the active LibVLC URL to the online result's `stream_url`, and both marker synchronizers run after `media_loaded` and state changes.

**New tests:** `tests/test_playlist_playing_indicator.py` covers (1) local playback marker staying on the engine path while the user selection remains on another row, and (2) online stream URL marker staying on the active result without replacing the selected result. These are UI-state regression tests with a controlled engine state; they do not prove a real audio stream was decoded.

### Windows Audio mute and endpoint changes

**Production change:** `krai_player/ui/main_window.py`. `WindowsMasterVolume` now reads/writes the default endpoint mute state, refreshes the endpoint when the default playback device ID changes, and the 180-ms sync poll mirrors external Windows mute changes to LibVLC/UI without changing the master scalar. Application mute toggles Windows endpoint and LibVLC together; increasing volume explicitly unmutes even if the slider is already at its maximum and emits no valueChanged event. Moving the slider above zero also unmutes a muted Windows endpoint. The master scalar remains unchanged during mute/unmute.

**New tests:** `tests/test_windows_volume_sync.py` covers endpoint mute round-trip, endpoint replacement, external Windows mute mirroring without changing volume, app mute propagation, and volume-up unmute at the slider ceiling. These are fake-endpoint tests; they do not establish actual Windows 11 Core Audio behaviour or absence of hardware/driver-specific jumps.

### Candidate commit and verification boundary

- Production fullscreen layout fix: `1e86992fdba3dc140d8d7379ce93266bde96284f`.
- Fullscreen layout regression using production helper: `29c3829c57be67922b8cbfe6e8c996b17dcb5e7d`.
- Playlist marker production fix: `8a1258b375d342138df89ea94bf5c99be605cbcb`.
- Playlist marker tests: `10a76dda2c88c5c528ad5c7e5a7ea5e756b84f89`.
- Windows endpoint mute/device production fix: `d13c187d3603f232f1bb7c5a74e5db62752a772e`.
- Windows endpoint tests: `f59c9b0be5f696f217180cdce6cabb5b21ac4d09`.
- Volume-up unmute production fix: `c5c0c7e7a1342823baeebb2e1479a1e44ae72df8`.
- Volume-up unmute regression test: `0fc836fc968b7eb535747a8764e8e9d45870a731`.
- Same-HWND/parent regression assertion: `4163771824c726b5bf32e0d8d5c86a320ec353eb`.

The Windows workflow repeatedly cancelled earlier attempts while these sequential commits were being pushed. A final run on the settled candidate commit is required; no tests from these new modules are claimed as passing yet. Real Windows 11 playback, LibVLC visible-frame coverage, HWND z-order/overlay behaviour, physical endpoint mute/device switching and live online audio playback remain unverified. No installer built from this candidate is yet available.

The 286-criterion totals remain unchanged until the final candidate regression and evidence review: DONE 0, PARTIAL 225, BROKEN 5, MISSING 39, UNVERIFIED 17.


## Repair-cycle update — online playback evidence and matrix accounting (2026-12-17)

### Online sources: implementation versus live acceptance

The repository contains provider adapters and a remote-URL path in `KraiPlaybackEngine.load_and_play()` (`media_new_location` for HTTP(S)). This is implementation evidence only. In this execution environment the provider API endpoints were not accessible for live JSON retrieval, no provider credentials were available to this session, and no LibVLC audio output device was available. Therefore **zero of the four providers is currently confirmed as live-searching and audibly playing a track**.

| Provider | Real request implemented | Stream resolution | Live result / LibVLC playback |
|---|---|---|---|
| Audius | `GET https://api.audius.co/v1/tracks/search?query=...&limit=...`; optional `x-api-key` | `/v1/tracks/{id}/stream` | Not run here; no returned track or audible playback evidence |
| Internet Archive | `advancedsearch.php` followed by `metadata/{identifier}`; allowlisted CC/Public Domain metadata and public MP3 only | HTTPS `archive.org/download/{identifier}/{filename}` | Not run here; no returned item or audible playback evidence |
| Jamendo | `GET https://api.jamendo.com/v3.0/tracks/` | Provider `audio` URL | Blocked until `KRAI_JAMENDO_CLIENT_ID` is configured; no live result/playback |
| SoundCloud | OAuth client-credentials token, then `GET /tracks` | Follow `/tracks/{id}/stream` redirect | Blocked until `KRAI_SOUNDCLOUD_CLIENT_ID` and `KRAI_SOUNDCLOUD_CLIENT_SECRET` are configured; no live result/playback |

No adapter is being described as a working streaming service until a real search response, track metadata, resolved stream URL, LibVLC state transition and audible output are captured for that provider.

### Matrix accounting

The master report contains **286 unique criterion rows with 286 unique IDs** (confirmed by counting the table rows in the current report). Current summary statuses remain: PARTIAL 225, BROKEN 5, MISSING 39, UNVERIFIED 17, DONE 0. For reporting purposes, 269 criteria have a preliminary source/status assessment (PARTIAL + BROKEN + MISSING); 17 remain explicitly unverified. **Fully acceptance-verified: 0/286.** This does not mean 269 end-to-end tests passed: the row-level evidence column includes pending tests and static implementation references, and physical Windows acceptance remains outstanding.

### Latest code/test commits in this cycle

- Online search refresh keeps the playing-stream marker: production `16d8f658dea8d7d80bf2728a68389c1db0fd7821`.
- Regression for online search refresh marker: `9df3f6b5417a732614c669dba848b7db7fa4051f`.
- Final fullscreen HWND parent assertion: `4163771824c726b5bf32e0d8d5c86a320ec353eb`.

The latest available Windows workflow run was still queued/in progress while this report was prepared. Do not treat it as a pass until the run finishes and the test, build, install/launch/uninstall and artifact-upload steps all report success. The previous successful installer artifact is from the earlier `758e88952c924e8c1426485789f35d780f6a38a9` candidate and does **not** contain the production fullscreen layout, playlist-marker or Windows mute changes recorded above.
