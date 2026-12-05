# TokenSaver

Лёгкий локальный плагин для экономии токенов в **Claude Code** и **Codex**.
Статус: V1 по документированному API, на живых платформах пока не проверялся. Исследование — [docs/RESEARCH.md](docs/RESEARCH.md), план — [docs/PLAN.md](docs/PLAN.md).

## Что делает
- Сокращает большие выводы команд (логи сборок, тестов, установки пакетов): оставляет ошибки,
  предупреждения, stack trace, итоговые строки и контекст вокруг них, схлопывает однотипный шум.
- Каждая пометка о вырезанном говорит, что именно убрано: `… [TokenSaver: пропущено строк: 328 (INFO 328;
  ошибок и предупреждений среди них нет)]`. Модель видит, что ничего важного не потеряно.
- В stack trace сворачивает серии из 3+ фреймов библиотек (site-packages, node_modules, `java.*`, Spring, JUnit …),
  оставляя фреймы кода проекта, последний фрейм и текст исключения (Python, JS/TS, Java/Kotlin).
- Строки «тест прошёл» (`::test_x PASSED`, `--- PASS:`) считаются шумом, итог (`5 passed in 1.2s`) остаётся.
- Сохраняет **полный оригинал** и даёт модели путь к нему прямо в сокращённом выводе.
- Не трогает diff, исходный код и команды чтения файлов (`git diff`, `cat`, `sed -n`, …).
- При любой ошибке или сомнении отдаёт исходный вывод (fail-open).
- Собирает локальную статистику: отдельно **оценку** по объёму текста и **фактические токены** из журналов платформ.
- Показывает повторные чтения файлов, повторные команды и дубли в CLAUDE.md/AGENTS.md (`analyze`, ничего не меняет).
- Оригиналы хранятся 14 дней (до 200 МБ на проект).
- Без сети, без AI-вызовов, без зависимостей (Python ≥ 3.9).

## Установка

### Claude Code
```bash
claude plugin marketplace add m4d0s/token-saver
claude plugin install tokensaver@tokensaver
```
Или для локальной проверки: `claude --plugin-dir /путь/к/token-saver`.

### Codex
Скачайте `tokensaver-<версия>.tar.gz` из [последнего релиза](https://github.com/m4d0s/token-saver/releases/latest),
распакуйте (`tar xzf`) и выполните:
```bash
python3 tokensaver-<версия>/hooks/tokensaver.py install-codex   # добавляет хуки в ~/.codex/hooks.json
```
Затем откройте Codex и одобрите хуки командой `/hooks` (хуки не запускаются без одобрения).
Команда сохраняет ваши прежние хуки и безопасна при повторном запуске (после обновления архива
запустите её снова, чтобы путь указывал на новую версию). Убрать: `install-codex --uninstall`.
Архив содержит и `.codex-plugin/plugin.json` с хуками (`$PLUGIN_ROOT`) для установки как плагина Codex,
но этот путь по документации не проверялся — основной способ выше. Вручную: `integrations/codex/hooks.json`.
Codex заменяет вывод только штатным `decision: block`, поэтому сокращённый вывод начинается с пометки
«команда ВЫПОЛНЕНА, это не блокировка». Режим «только измерение»: `"codex_replace_output": false`.

### Без маркетплейса (любая платформа)
Из архива релиза для одного сеанса Claude Code: `claude --plugin-dir ./tokensaver-<версия>`.

## Релизы
- На каждый PR работает CI (`.github/workflows/ci.yml`): тесты на Linux/macOS/Windows, проверка версий и манифестов,
  пробная сборка, `claude plugin validate`.
- После merge в `main` workflow `Release` повторяет проверки и, если версии из `plugin.json` ещё нет среди тегов,
  собирает `tokensaver-<версия>.zip`, `.tar.gz`, `SHA256SUMS` и публикует GitHub Release `v<версия>` с заметками.
- Чтобы выпустить новую версию, поднимите её в PR одновременно в `.claude-plugin/plugin.json`,
  `.codex-plugin/plugin.json`, `tokensaver/__init__.py` и `pyproject.toml` (CI проверит, что они совпадают).
  Без повышения версии релиз не создаётся (Claude Code тоже не обновляет плагин без смены версии).

## Как увидеть результат
Хуки работают в **Claude Code** (терминал, десктоп, Cowork) и **Codex**. В обычном чате claude.ai хуки
не запускаются, поэтому там плагин ничего не сокращает и показать ему нечего.

- **Сразу после сокращения** Claude Code показывает строку вида
  `TokenSaver: вывод сокращён 52 341 → 3 120 симв. (−94%, ~12 305 ток., оценка); за сессию ~30 000 ток. в 3 выводах`.
  Это сообщение для человека, в контекст модели оно не попадает. Отключить: `"notify": false` в настройках.
  В Codex то же поле `systemMessage` передаётся по документации, на живом Codex не проверялось.
- **`/tokensaver:stats`** — отчёт по проекту: сколько выводов сокращено, символы до/после, оценка
  сэкономленных токенов и отдельно фактический расход из журналов Claude Code.
- **`/tokensaver:status`** — текущие настройки и состояние алгоритмов.
- **Строка статуса** (по желанию): добавьте в `~/.claude/settings.json`
  ```json
  { "statusLine": { "type": "command",
      "command": "python3 \"<путь к плагину>/hooks/tokensaver.py\" statusline" } }
  ```
  Под полем ввода будет `TokenSaver: сессия ~4.9k ток. · проект ~120k ток. (оценка)`.
  Плагин не может включить строку статуса сам, это настройка пользователя. Путь к плагину покажет
  `/tokensaver:status` (строка «Плагин»); после обновления плагина путь меняется, его нужно поправить.
- В Codex и из терминала: `python3 <путь к плагину>/hooks/tokensaver.py stats`.

Цифры «оценка» считаются по объёму текста (символы / 4). Подтверждённый расход токенов берётся
только из журналов платформы и появляется после завершения ответа.

## Команды
```bash
python3 hooks/tokensaver.py stats            # статистика проекта (--brief одной строкой, --session ID)
python3 hooks/tokensaver.py statusline       # строка для statusLine Claude Code
python3 hooks/tokensaver.py status           # настройки и состояние алгоритмов
python3 hooks/tokensaver.py show <id>        # полный оригинал
python3 hooks/tokensaver.py run -- npm test  # выполнить и вывести сокращённо (работает в любой платформе)
python3 hooks/tokensaver.py analyze          # повторные чтения/команды и дубли инструкций (только отчёт)
python3 hooks/tokensaver.py disable          # выключить для проекта (enable — включить)
python3 hooks/tokensaver.py clear            # удалить оригиналы и сбросить статистику проекта
```

## Отключение
- Для проекта: `tokensaver disable` (пишет `.tokensaver.json`).
- Глобально и мгновенно: `TOKENSAVER_DISABLE=1`.
- Полностью: `claude plugin uninstall tokensaver`; для Codex удалить записи из `~/.codex/hooks.json`.
- Данные: `~/.tokensaver/` можно удалить целиком.

## Настройки
`~/.tokensaver/config.json` или `<проект>/.tokensaver.json`:
```json
{ "profile": "balanced", "output_mode": "adaptive", "adaptation": "auto",
  "threshold_chars": 8000, "locked": ["threshold_chars"] }
```
`profile`: conservative | balanced | aggressive. `adaptation`: auto | recommend | fixed.
Ключи из `locked` адаптация не меняет.
`"fold_library_frames": false` выключает сворачивание фреймов библиотек.

## Тесты
Эталонные логи в `tests/fixtures/` (pytest, jest, Maven, pip, cargo, лог Odoo): для каждого лога файл `.expect`
перечисляет строки, которые обязаны остаться дословно при любом профиле. Пересоздать: `python3 tests/fixtures/generate.py`.
```bash
python3 -m unittest discover -s tests -v
```
