# TokenSaver

Лёгкий локальный плагин для экономии токенов в **Claude Code** и **Codex**.
Статус: V1 по документированному API, на живых платформах пока не проверялся. Исследование — [docs/RESEARCH.md](docs/RESEARCH.md), план — [docs/PLAN.md](docs/PLAN.md).

## Что делает
- Сокращает большие выводы команд (логи сборок, тестов, установки пакетов): оставляет ошибки,
  предупреждения, stack trace, итоговые строки и контекст вокруг них, схлопывает однотипный шум.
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
Скопируйте `integrations/codex/hooks.json` в `~/.codex/hooks.json` (или объедините с существующим),
замените `/ABSOLUTE/PATH` на путь к репозиторию и одобрите хуки командой `/hooks` в Codex.
Codex заменяет вывод только штатным `decision: block`, поэтому сокращённый вывод начинается с пометки
«команда ВЫПОЛНЕНА, это не блокировка». Режим «только измерение»: `"codex_replace_output": false`.

## Команды
```bash
python3 bin/tokensaver stats            # статистика проекта
python3 bin/tokensaver status           # настройки и состояние алгоритмов
python3 bin/tokensaver show <id>        # полный оригинал
python3 bin/tokensaver run -- npm test  # выполнить и вывести сокращённо (работает в любой платформе)
python3 bin/tokensaver analyze          # повторные чтения/команды и дубли инструкций (только отчёт)
python3 bin/tokensaver disable          # выключить для проекта (enable — включить)
python3 bin/tokensaver clear            # удалить оригиналы и сбросить статистику проекта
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

## Тесты
```bash
python3 -m unittest discover -s tests -v
```
